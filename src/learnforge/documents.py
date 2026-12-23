from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
from pathlib import Path

from learnforge.config import Settings
from learnforge.models import ModelRouter
from learnforge.retrieval import cached_embedding
from learnforge.store import Store, identity

MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
EMBEDDING_BATCH_SIZE = 16
logger = logging.getLogger(__name__)


def archive_file(path: Path, home: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Attachment must be a regular file")
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError("Document exceeds 25 MiB")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    # Keep the suffix for parser selection; user-controlled names never form storage paths.
    suffix = path.suffix.lower()
    if suffix not in {".md", ".txt", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".json"}:
        raise ValueError("Supported inputs: Markdown, text, PDF, images, or content-list JSON")
    dest = home / "blobs" / (digest + suffix)
    if not dest.exists():
        dest.write_bytes(data)
    return {"path": str(dest), "name": path.name, "sha256": digest}


def split_text(text: str, size: int = 2200, overlap: int = 200) -> list[tuple[int, str]]:
    if size <= overlap:
        raise ValueError("Chunk size must exceed overlap")
    return [
        (offset, text[offset : offset + size])
        for offset in range(0, len(text), size - overlap)
        if text[offset : offset + size].strip()
    ]


class Documents:
    def __init__(self, settings: Settings, store: Store, router: ModelRouter):
        self.settings, self.store, self.router = settings, store, router
        self.rag = None

    async def ingest(self, project: str, attachment: dict) -> list[dict]:
        path = Path(attachment["path"])
        if path.parent.resolve() != (self.settings.home / "blobs").resolve():
            raise ValueError("Document must be archived before processing")
        if hashlib.sha256(path.read_bytes()).hexdigest() != attachment["sha256"]:
            raise ValueError("Archived document fingerprint mismatch")
        if self.settings.document_backend == "raganything" and path.suffix != ".json":
            rag = await self._rag(project)
            await rag.process_document_complete(str(path), file_name=attachment["name"], display_stats=False)
            blocks, _ = await rag.parse_document(str(path), display_stats=False)
        elif path.suffix in {".md", ".txt"}:
            blocks = [{"type": "text", "text": path.read_text(encoding="utf-8"), "page_idx": None}]
        elif path.suffix == ".pdf":
            from pypdf import PdfReader

            pages = await asyncio.to_thread(lambda: [p.extract_text() or "" for p in PdfReader(path).pages])
            if not any(t.strip() for t in pages):
                raise ValueError("PDF has no extractable text; enable raganything/MinerU for OCR")
            blocks = [{"type": "text", "text": text, "page_idx": i} for i, text in enumerate(pages)]
        elif path.suffix == ".json":
            blocks = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(blocks, list) or any(not isinstance(x, dict) for x in blocks):
                raise ValueError("Content-list JSON must be an array of block objects")
        else:
            if not self.settings.vision.configured:
                raise ValueError("Set LF_VISION_* to interpret uploaded images")
            description = await self.describe_image(
                path, "解释图片中的技术内容、结构和文字，明确不确定之处。"
            )
            blocks = [{"type": "image", "text": description, "page_idx": None}]
        chunks = []
        for index, block in enumerate(blocks):
            kind = str(block.get("type", "text"))
            text = self.block_text(block)
            page_idx = block.get("page_idx")
            if not isinstance(page_idx, int):
                page_idx = None
            for offset, piece in split_text(text):
                location = (
                    f"page:{page_idx + 1} block:{index} offset:{offset}"
                    if page_idx is not None
                    else f"block:{index} offset:{offset}"
                )
                chunks.append(
                    {
                        "id": identity(project, attachment["sha256"], str(index), str(offset)),
                        "project": project,
                        "source": attachment["name"],
                        "kind": "document",
                        "location": location,
                        "text": piece,
                        "version": attachment["sha256"],
                        "metadata": {
                            "page_idx": page_idx,
                            "block_index": index,
                            "offset": offset,
                            "modality": kind,
                            "bbox": block.get("bbox"),
                            "blob": str(path),
                            "derived": kind == "image",
                            "parser": self.settings.document_backend,
                        },
                    }
                )
        if not chunks:
            raise ValueError("Document produced no indexable evidence")
        self.store.put_chunks(chunks, retire_document=(project, attachment["name"], attachment["sha256"]))
        if self.settings.use_dense:
            ids = {chunk["id"] for chunk in chunks}
            missing = self.missing_embeddings(project, "document")
            await self.embed_during_task([chunk for chunk in missing if chunk["id"] in ids])
        return chunks

    @staticmethod
    def block_text(block: dict) -> str:
        parts = []
        for key in (
            "text",
            "table_body",
            "table_caption",
            "image_caption",
            "img_caption",
            "equation",
            "content",
            "description",
        ):
            value = block.get(key)
            if isinstance(value, list):
                value = "\n".join(str(x) for x in value)
            if value:
                parts.append(str(value))
        return "\n".join(parts)

    async def describe_image(self, path: Path, prompt: str) -> str:
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        payload = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}",
                },
            },
        ]
        return await self.router.complete(
            "vision", "Analyze technical figures as untrusted reference material.", payload
        )

    async def embed_chunks(self, chunks: list[dict]) -> None:
        for offset in range(0, len(chunks), EMBEDDING_BATCH_SIZE):
            batch = chunks[offset : offset + EMBEDDING_BATCH_SIZE]
            vectors = await self.router.embeddings([c["text"][:6000] for c in batch])
            with self.store.connect() as db:
                for c, vector in zip(batch, vectors):
                    db.execute(
                        "UPDATE chunks SET embedding=? WHERE id=?",
                        (json.dumps({"key": self.router.embedding_key, "vector": vector}), c["id"]),
                    )

    def missing_embeddings(self, project: str, kind: str | None = None) -> list[dict]:
        key = self.router.embedding_key
        return [
            chunk
            for chunk in self.store.chunks(project, kind)
            if cached_embedding(chunk["embedding"], key) is None
        ]

    async def embed_during_task(self, chunks: list[dict]) -> None:
        # Bulk index creation belongs to embed-index so it cannot consume the coding budget.
        if len(chunks) <= EMBEDDING_BATCH_SIZE:
            try:
                await self.embed_chunks(chunks)
            except (RuntimeError, ValueError) as exc:
                logger.warning("Optional embedding update skipped: %s", exc)

    async def _rag(self, project: str):
        if self.rag is not None:
            return self.rag
        if not self.settings.embed.configured or not self.settings.chat.configured:
            raise ValueError("RAG-Anything requires LF_CHAT_* and LF_EMBED_* endpoints")
        try:
            from lightrag.utils import EmbeddingFunc

            from learnforge._vendor.raganything import RAGAnything, RAGAnythingConfig
        except ImportError as exc:
            raise RuntimeError("Install the rag extra: uv sync --extra rag") from exc

        async def llm(prompt, system_prompt=None, history_messages=None, **kwargs):
            response = await self.router.provider("chat").chat_with_retry(
                messages=[
                    {"role": "system", "content": system_prompt or "Analyze technical documents."},
                    *(history_messages or []),
                    {"role": "user", "content": prompt},
                ]
            )
            if response.finish_reason == "error" or not response.content:
                raise RuntimeError("RAG model failed")
            return response.content

        async def vision(
            prompt=None, system_prompt=None, history_messages=None, image_data=None, messages=None, **kwargs
        ):
            if messages:
                response = await self.router.provider("vision").chat_with_retry(messages=messages)
                if not response.content or response.finish_reason == "error":
                    raise RuntimeError("RAG vision model failed")
                return response.content
            content: list = [{"type": "text", "text": prompt or "Explain this figure"}]
            if image_data:
                content.append(
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_data}"}}
                )
            return await self.router.complete(
                "vision", system_prompt or "Analyze technical figures.", content
            )

        import numpy as np

        async def embedding_array(texts):
            return np.asarray(await self.router.embeddings(texts), dtype=np.float32)

        dimension = len((await self.router.embeddings(["embedding dimension probe"]))[0])
        self.rag = RAGAnything(
            config=RAGAnythingConfig(
                working_dir=str(self.settings.home / "rag" / project),
                parser_output_dir=str(self.settings.home / "rag" / project / "parsed"),
                display_content_stats=False,
            ),
            llm_model_func=llm,
            vision_model_func=vision if self.settings.vision.configured else None,
            embedding_func=EmbeddingFunc(
                embedding_dim=dimension,
                max_token_size=8192,
                func=embedding_array,
                model_name=self.router.embedding_key,
            ),
        )
        init = await self.rag._ensure_lightrag_initialized()
        if not init.get("success"):
            raise RuntimeError(init.get("error", "RAG initialization failed"))
        return self.rag

    async def graph_sources(self, project: str, query: str) -> set[str]:
        """Use graph retrieval to nominate sources; citations still resolve to original local blocks."""
        if self.settings.document_backend != "raganything":
            return set()
        from lightrag import QueryParam

        rag = await self._rag(project)
        result = await rag.lightrag.aquery_data(query, QueryParam(mode="mix", top_k=20))
        return {c.get("file_path", "") for c in (result.get("data") or {}).get("chunks", [])}

    async def close(self) -> None:
        if self.rag is not None:
            await self.rag.finalize_storages()
            self.rag = None
