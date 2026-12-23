"""
Specialized processors for different modalities

Includes:
- ContextExtractor: Universal context extraction for multimodal content
- ImageModalProcessor: Specialized processor for image content
- TableModalProcessor: Specialized processor for table content
- EquationModalProcessor: Specialized processor for equation content
- GenericModalProcessor: Processor for other modal content
"""

# 上下文的提取、图像/表格/公式/通用的内容的处理

import re
import json
import time
import base64
from typing import Dict, Any, Tuple, List
from pathlib import Path
from dataclasses import dataclass

from lightrag.utils import (
    logger,
    compute_mdhash_id,
)
from lightrag.lightrag import LightRAG
from dataclasses import asdict
# 将对象的属性转换为字典的形式的操作； 
from lightrag.kg.shared_storage import get_namespace_data, get_pipeline_status_lock
from lightrag.operate import extract_entities, merge_nodes_and_edges
# 提取实体 + 合并节点和边的关系； 

# Import prompt templates
from learnforge._vendor.raganything.prompt import PROMPTS
from learnforge._vendor.raganything.utils import (
    format_table_body,
    get_equation_text_and_format,
    get_table_body,
    normalize_caption_list,
)


@dataclass
class ContextConfig:
    """Configuration for context extraction"""

    context_window: int = 1  # Window size for context extraction
    context_mode: str = "page"  # "page", "chunk", "token"
    max_context_tokens: int = 2000  # Maximum context tokens
    include_headers: bool = True  # Whether to include headers/titles
    include_captions: bool = True  # Whether to include image/table captions
    filter_content_types: List[str] = None  # Content types to include

    def __post_init__(self):
        if self.filter_content_types is None:
            self.filter_content_types = ["text"]
            # 默认是只是允许这个类型的数据存在其中的； 


class ContextExtractor:
    """Universal context extractor supporting multiple content source formats"""

    def __init__(self, config: ContextConfig = None, tokenizer=None):
        """Initialize context extractor

        Args:
            config: Context extraction configuration
            tokenizer: Tokenizer for accurate token counting
        """
        self.config = config or ContextConfig()
        self.tokenizer = tokenizer

    def extract_context(
        self,
        content_source: Any,
        current_item_info: Dict[str, Any],
        content_format: str = "auto",
    ) -> str:
        """Extract context for current item from content source

        Args:
            content_source: Source content (list, dict, or other format)
            current_item_info: Information about current item (page_idx, index, etc.)
            content_format: Format hint for content source ("minerU", "text_chunks", "auto", etc.)

        Returns:
            Extracted context text
        """
        if not content_source and not self.config.context_window:
            return ""

        try:
            # Use format hint if provided, otherwise auto-detect
            if content_format == "minerU" and isinstance(content_source, list):
                return self._extract_from_content_list(
                    content_source, current_item_info
                )
            elif content_format == "text_chunks" and isinstance(content_source, list):
                return self._extract_from_text_chunks(content_source, current_item_info)
            elif content_format == "text" and isinstance(content_source, str):
                return self._extract_from_text_source(content_source, current_item_info)
            else:
                # Auto-detect content source format
                if isinstance(content_source, list):
                    return self._extract_from_content_list(
                        content_source, current_item_info
                    )
                elif isinstance(content_source, dict):
                    return self._extract_from_dict_source(
                        content_source, current_item_info
                    )
                elif isinstance(content_source, str):
                    return self._extract_from_text_source(
                        content_source, current_item_info
                    )
                else:
                    logger.warning(
                        f"Unsupported content source type: {type(content_source)}"
                    )
                    return ""
        except Exception as e:
            logger.error(f"Error extracting context: {e}")
            return ""

    def _extract_from_content_list(
        self, content_list: List[Dict], current_item_info: Dict
    ) -> str:
        """Extract context from MinerU-style content list

        Args:
            content_list: List of content items with page_idx and type info
            current_item_info: Current item information

        Returns:
            Context text from surrounding pages/chunks
        """
        if self.config.context_mode == "page":
            return self._extract_page_context(content_list, current_item_info)
        elif self.config.context_mode == "chunk":
            return self._extract_chunk_context(content_list, current_item_info)
        else:
            return self._extract_page_context(content_list, current_item_info)

    def _extract_page_context(
        self, content_list: List[Dict], current_item_info: Dict
    ) -> str:
        """Extract context based on page boundaries

        Args:
            content_list: List of content items
            current_item_info: Current item with page_idx

        Returns:
            Context text from surrounding pages
        """
        current_page = current_item_info.get("page_idx", 0)
        window_size = self.config.context_window

        start_page = max(0, current_page - window_size)
        end_page = current_page + window_size + 1

        context_texts = []

        for item in content_list:
            item_page = item.get("page_idx", 0)
            item_type = item.get("type", "")

            # Check if item is within context window and matches filter criteria
            if (
                start_page <= item_page < end_page
                and item_type in self.config.filter_content_types # 在允许使用的数据范围内部的时候；
            ):
                text_content = self._extract_text_from_item(item)
                if text_content and text_content.strip():
                    # Add page marker for better context understanding
                    if item_page != current_page:
                        context_texts.append(f"[Page {item_page}] {text_content}")
                    else:
                        context_texts.append(text_content)

        context = "\n".join(context_texts)
        return self._truncate_context(context)

    def _extract_chunk_context(
        self, content_list: List[Dict], current_item_info: Dict
    ) -> str:
        """Extract context based on content chunks

        Args:
            content_list: List of content items
            current_item_info: Current item with index info

        Returns:
            Context text from surrounding chunks
        """
        current_index = current_item_info.get("index", 0)
        window_size = self.config.context_window

        start_idx = max(0, current_index - window_size)
        end_idx = min(len(content_list), current_index + window_size + 1)

        context_texts = []

        for i in range(start_idx, end_idx):
            if i != current_index:
                item = content_list[i]
                item_type = item.get("type", "")

                if item_type in self.config.filter_content_types:
                    text_content = self._extract_text_from_item(item)
                    if text_content and text_content.strip():
                        context_texts.append(text_content)

        context = "\n".join(context_texts)
        return self._truncate_context(context)

    def _extract_text_from_item(self, item: Dict) -> str:
        """Extract text content from a content item

        Args:
            item: Content item dictionary

        Returns:
            Extracted text content
        """
        item_type = item.get("type", "")

        if item_type == "text":
            text = item.get("text", "")
            text_level = item.get("text_level", 0)

            # Add header indication for structured content·
            if self.config.include_headers and text_level > 0:
                return f"{'#' * text_level} {text}"
            return text

        elif item_type == "image" and self.config.include_captions:
            captions = item.get("image_caption", item.get("img_caption", []))
            if captions:
                return f"[Image: {', '.join(captions)}]"

        elif item_type == "table" and self.config.include_captions:
            captions = item.get("table_caption", [])
            if captions:
                return f"[Table: {', '.join(captions)}]"

        return ""

    def _extract_from_dict_source(
        self, dict_source: Dict, current_item_info: Dict
    ) -> str:
        """Extract context from dictionary-based content source

        Args:
            dict_source: Dictionary containing content
            current_item_info: Current item information

        Returns:
            Extracted context text
        """
        # Handle different dictionary structures
        if "content" in dict_source:
            context = str(dict_source["content"])
        elif "text" in dict_source:
            context = str(dict_source["text"])
        else:
            # Try to extract any string values
            text_parts = []
            for value in dict_source.values():
                if isinstance(value, str):
                    text_parts.append(value)
            context = "\n".join(text_parts)

        return self._truncate_context(context)

    def _extract_from_text_source(
        self, text_source: str, current_item_info: Dict
    ) -> str:
        """Extract context from plain text source

        Args:
            text_source: Plain text content
            current_item_info: Current item information

        Returns:
            Truncated text context
        """
        return self._truncate_context(text_source)

    def _extract_from_text_chunks(
        self, text_chunks: List[str], current_item_info: Dict
    ) -> str:
        """Extract context from simple text chunks list

        Args:
            text_chunks: List of text strings
            current_item_info: Current item information with index

        Returns:
            Context text from surrounding chunks
        """
        current_index = current_item_info.get("index", 0)
        window_size = self.config.context_window

        start_idx = max(0, current_index - window_size)
        end_idx = min(len(text_chunks), current_index + window_size + 1)

        context_texts = []
        for i in range(start_idx, end_idx):
            if i != current_index:  # Exclude current chunk
                if i < len(text_chunks):
                    chunk_text = str(text_chunks[i]).strip()
                    if chunk_text:
                        context_texts.append(chunk_text)

        context = "\n".join(context_texts)
        return self._truncate_context(context)

    def _truncate_context(self, context: str) -> str:
        """Truncate context to maximum token limit

        Args:
            context: Context text to truncate

        Returns:
            Truncated context text
        """
        if not context:
            return ""

        # Use tokenizer if available for accurate token counting
        if self.tokenizer:
            tokens = self.tokenizer.encode(context)
            if len(tokens) <= self.config.max_context_tokens:
                return context

            # Truncate to max tokens and decode back to text
            truncated_tokens = tokens[: self.config.max_context_tokens]
            truncated_text = self.tokenizer.decode(truncated_tokens)

            # Try to end at a sentence boundary
            last_period = truncated_text.rfind(".")
            # 从右侧到左侧查找第一个 . 符号的所在的位置； 
            # 防止截断的时候在中间截断了句子的内容； 
            last_newline = truncated_text.rfind("\n")

            if last_period > len(truncated_text) * 0.8:
                return truncated_text[: last_period + 1]
            elif last_newline > len(truncated_text) * 0.8:
                return truncated_text[:last_newline]
            else:
                return truncated_text + "..." 
                # 对应是一个在一个非常长的句子的中间的位置上截断的情况下；实现的效果； 
        else:
            # 没有对应的编码器的时候的情况； 
            # Fallback to character-based truncation if no tokenizer
            if len(context) <= self.config.max_context_tokens:
                return context

            # Simple truncation - fallback when no tokenizer available
            truncated = context[: self.config.max_context_tokens]

            # Try to end at a sentence boundary
            last_period = truncated.rfind(".")
            last_newline = truncated.rfind("\n")

            if last_period > len(truncated) * 0.8:
                return truncated[: last_period + 1]
            elif last_newline > len(truncated) * 0.8:
                return truncated[:last_newline]
            else:
                return truncated + "..."


class BaseModalProcessor:
    """Base class for modal processors"""

    def __init__(
        self,
        lightrag: LightRAG,
        modal_caption_func, # 生成对应的VLM描述内容的功能？？ 
        context_extractor: ContextExtractor = None,
    ):
        """Initialize base processor

        Args:
            lightrag: LightRAG instance
            modal_caption_func: Function for generating descriptions
            context_extractor: Context extractor instance
        """
        self.lightrag = lightrag
        self.modal_caption_func = modal_caption_func

        # Use LightRAG's storage instances
        self.text_chunks_db = lightrag.text_chunks
        self.chunks_vdb = lightrag.chunks_vdb
        self.entities_vdb = lightrag.entities_vdb
        self.relationships_vdb = lightrag.relationships_vdb
        self.knowledge_graph_inst = lightrag.chunk_entity_relation_graph

        # Use LightRAG's configuration and functions
        self.embedding_func = lightrag.embedding_func
        self.llm_model_func = lightrag.llm_model_func
        build_global_config = getattr(lightrag, "_build_global_config", None)
        if callable(build_global_config):
            self.global_config = build_global_config()
        else:
            self.global_config = asdict(lightrag) # 将lightrag 对象转换为全局的配置的内容的操作； 
        self.hashing_kv = lightrag.llm_response_cache
        self.tokenizer = lightrag.tokenizer

        # Initialize context extractor with tokenizer if not provided
        if context_extractor is None:
            self.context_extractor = ContextExtractor(tokenizer=self.tokenizer)
        else:
            self.context_extractor = context_extractor
            # Update tokenizer if context_extractor doesn't have one
            if self.context_extractor.tokenizer is None:
                self.context_extractor.tokenizer = self.tokenizer

        # Content source for context extraction
        self.content_source = None
        self.content_format = "auto"

    def set_content_source(self, content_source: Any, content_format: str = "auto"):
        """Set content source for context extraction

        Args:
            content_source: Source content for context extraction
            content_format: Format of content source ("minerU", "text_chunks", "auto")
        """
        self.content_source = content_source
        self.content_format = content_format
        logger.info(f"Content source set with format: {content_format}")

    def _get_context_for_item(self, item_info: Dict[str, Any]) -> str:
        """Get context for current processing item

        Args:
            item_info: Information about current item (page_idx, index, etc.)

        Returns:
            Context text for the item

        """
        if not self.content_source:
            return ""

        try:
            context = self.context_extractor.extract_context(
                self.content_source, item_info, self.content_format
            )
            if context:
                logger.debug(
                    f"Extracted context of length {len(context)} for item: {item_info}"
                )
            return context
        except Exception as e:
            logger.error(f"Error getting context for item {item_info}: {e}")
            return ""

    async def generate_description_only(
        self,
        modal_content,
        content_type: str,
        item_info: Dict[str, Any] = None,
        entity_name: str = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Generate text description and entity info only, without entity relation extraction.
        Used for batch processing stage 1.

        Args:
            modal_content: Modal content to process
            content_type: Type of modal content
            item_info: Item information for context extraction
            entity_name: Optional predefined entity name

        Returns:
            Tuple of (description, entity_info) 处理器根据对应的同页或者是相邻的页面的当中的文字去辅助理解这个表格的内容； 
            可检索的文字描述信息 
            对应的主实体信息 
            但是暂时并不抽取实体之间的关系； 
            Dict[str,Any] 其中有"entity_name" "entity_type" 这样的类型的内容； 
        """
        # Subclasses must implement this method
        raise NotImplementedError("Subclasses must implement this method")

    async def generate_chunk_sections(
        self,
        modal_content,
        content_type: str,
        item_info: Dict[str, Any] = None, # page_index  index content_list 当中对应的index type content_type内容； 
        entity_name: str = None,
    ) -> List[Dict[str, Any]]:
        """Generate one or more chunk sections for a single modal item.

        This is the 1->N counterpart of :meth:`generate_description_only`. Most
        processors map one item to exactly one chunk, so the default simply wraps
        ``generate_description_only`` in a single-element list. Processors that may
        emit several ordered chunks for one item (e.g. long audio/video split into
        time windows) override this to return multiple sections.

        Each section is a dict with keys:
            - ``description``: the section text
            - ``entity_info``: the entity dict for this section
            - ``window_meta``: optional ``{"start", "end", "part", "total"}`` used
              by the chunk template / entity naming; ``None`` for single-section items.

        Returns:
            List of section dicts (at least one element).
        """
        description, entity_info = await self.generate_description_only(
            modal_content, content_type, item_info, entity_name
        )
        return [
            {
                "description": description,
                "entity_info": entity_info,
                "window_meta": None,
                # 视频和音频对应的内容的 window_meta 的元信息内容； 
            }
        ]

    def _count_tokens(self, text: str) -> int:
        """Best-effort token count, falling back to a char-based estimate."""
        if self.tokenizer is not None:
            try:
                return len(self.tokenizer.encode(text))
            except Exception:
                pass
        # Rough fallback (~4 chars/token) when no tokenizer is available
        return max(1, len(text) // 4)

    def _chunk_token_budget(self, default: int = 1200) -> int:
        """Token budget per modal chunk, derived from LightRAG's chunk size."""
        try:
            value = self.global_config.get("chunk_token_size", default)
        except AttributeError:
            value = default
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = default
        return value if value > 0 else default

    async def _create_entity_and_chunk(
        self,
        modal_chunk: str, # 多模态的内容描述 通过LLM VLM 生成的可以检索的文本内容； 
        entity_info: Dict[str, Any],# 实体的信息内容，entity_name entity_type summary 这样的内容； 
        # 生成的关于这个表格自身的主要实体内容； 
        file_path: str,
        batch_mode: bool = False,# 是否是批量处理的模式；
        doc_id: str = None,
        chunk_order_index: int = 0, # 对应位入库之后的chunk的顺序编号信息内容；
    ) -> Tuple[str, Dict[str, Any]]:
        """Create entity and text chunk"""
        # Create chunk
        chunk_id = compute_mdhash_id(str(modal_chunk), prefix="chunk-")
        tokens = len(self.tokenizer.encode(modal_chunk))

        # Use provided doc_id or generate one from chunk_id for backward compatibility
        actual_doc_id = doc_id if doc_id else chunk_id

        chunk_data = {
            "tokens": tokens,
            "content": modal_chunk,
            "chunk_order_index": chunk_order_index,
            "full_doc_id": actual_doc_id,  # Use proper document ID
            "file_path": file_path,
        }

        # Store chunk
        await self.text_chunks_db.upsert({chunk_id: chunk_data})
        """ 保存chunk的正文和元信息，随后按照id进行读取 """

        # Store chunk in vector database for retrieval
        # 保存原文的数据内容+按照语义搜索这段原文的内容
        chunk_vdb_data = {
            chunk_id: {
                "content": modal_chunk,
                "full_doc_id": actual_doc_id,
                "tokens": tokens,
                "chunk_order_index": chunk_order_index,
                "file_path": file_path,
            }
        }
        await self.chunks_vdb.upsert(chunk_vdb_data)
        """ 建立向量索引，按照语义进行搜索 """
        # Create entity node
        node_data = {
            "entity_id": entity_info["entity_name"],
            "entity_type": entity_info["entity_type"],
            "description": entity_info["summary"],
            "source_id": chunk_id, # 来源的chunk_id 内容 
            # chunk 随后通过full_doc_id 去获取到我们所需要的完整的原始的文档的内容；
            "file_path": file_path,
            "created_at": int(time.time()),
        }
        # 创建该模态内容的主实体节点；

        await self.knowledge_graph_inst.upsert_node(
            entity_info["entity_name"], node_data
        ) # 创建更多的图谱节点位置； 
        # 创建并且插入对应的实体节点内容；进来

        # Insert entity into vector database
        entity_vdb_data = {
            compute_mdhash_id(entity_info["entity_name"], prefix="ent-"): {
                "entity_name": entity_info["entity_name"],
                "entity_type": entity_info["entity_type"],
                "content": f"{entity_info['entity_name']}\n{entity_info['summary']}",
                "source_id": chunk_id,
                "file_path": file_path,
            }
        }
        await self.entities_vdb.upsert(entity_vdb_data)
        # 插入到实体信息向量数据库

        # Process entity and relationship extraction
        chunk_results = await self._process_chunk_for_extraction(
            chunk_id, entity_info["entity_name"], batch_mode # 为True
        ) # 读取合并写入 其中含有多个的相同的实体选择最后去统一合并是好的；

        return (
            entity_info["summary"], # 主实体的摘要；
            {
                "entity_name": entity_info["entity_name"],
                "entity_type": entity_info["entity_type"],
                "description": entity_info["summary"],
                "chunk_id": chunk_id,
            }, # 主实体信息；
            chunk_results, # 实体关系抽取结果； 
            # maybe_nodes，maybe_edges  实体名称和实体对 
            # 其中包含从主实体中进一步抽取到的实体，关系以及补充的对应的 belongs to的关系
        )

        # 首先保存多模态的描述chunk和主实体内容； 

        # 随后从其中抽取更多的实体和关系内容，并且按照需求合并到我们的知识图谱当中去；

        """ 
        text_chunks_db:保存的是chunk的完整的原始的记录内容，可以理解为资料档案库的内容； 
        chunk_data 保存原文的内容 ，记录chunk属于的是那一份的文档内容  记录其在文档当中的顺序情况； 
        在检索命中之后提供可以引用的上下文的内容； 真实内容的权威的记录； 
         
          chunks_vdb : 保存同一个chunk的可向量化内容+必要的元数据，向量数据通常按照
           content:model_chunk 生成embedding 支持语义的检索操作； 
            
        knowledge_graph_inst: 保存的是实体节点的内容，包含了实体的名称、类型、描述、来源chunk_id、文件路径等信息；
        和其后续的“关系边” 首先创建好对应的实体节点，随后抽取到相关的关系内容； 
        """

    @staticmethod
    def _strip_thinking_tags(text: str) -> str:
        """Remove <think>/<thinking> tags produced by reasoning models.

        Models such as DeepSeek-R1 and Qwen2.5-think wrap their internal
        chain-of-thought in ``<think>…</think>`` or ``<thinking>…</thinking>``
        blocks before emitting the final answer.  When JSON parsing fails and
        the raw LLM response is used as a fallback, storing the entire response
        (including the reasoning preamble) pollutes the knowledge graph with
        internal model thoughts rather than actual content descriptions.

        This helper strips those blocks so that only the final answer text is
        stored or surfaced to callers.
        """
        import re

        cleaned = re.sub(
            r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE
        )
        cleaned = re.sub(
            r"<thinking>.*?</thinking>", "", cleaned, flags=re.DOTALL | re.IGNORECASE
        )
        return cleaned.strip()

    def _robust_json_parse(self, response: str) -> dict:
        """Robust JSON parsing with multiple fallback strategies"""

        # Strategy 1: Try direct parsing first
        for json_candidate in self._extract_all_json_candidates(response):
            result = self._try_parse_json(json_candidate)
            if result:
                return result

        # Strategy 2: Try with basic cleanup
        for json_candidate in self._extract_all_json_candidates(response):
            cleaned = self._basic_json_cleanup(json_candidate)
            result = self._try_parse_json(cleaned)
            if result:
                return result

        # Strategy 3: Try progressive quote fixing
        for json_candidate in self._extract_all_json_candidates(response):
            fixed = self._progressive_quote_fix(json_candidate)
            result = self._try_parse_json(fixed)
            if result:
                return result

        # Strategy 4: Fallback to regex field extraction
        return self._extract_fields_with_regex(response)

    def _extract_all_json_candidates(self, response: str) -> list:
        """Extract all possible JSON candidates from response"""
        candidates = []

        import re

        # Pre-process: Remove thinking/reasoning tags that some models use
        # This handles models like qwen2.5-think, deepseek-r1 that wrap reasoning in tags
        cleaned_response = re.sub(
            r"<think>.*?</think>", "", response, flags=re.DOTALL | re.IGNORECASE
        )
        cleaned_response = re.sub(
            r"<thinking>.*?</thinking>",
            "",
            cleaned_response,
            flags=re.DOTALL | re.IGNORECASE,
        )

        # Method 1: JSON in code blocks
        json_blocks = re.findall(
            r"```(?:json)?\s*(\{.*?\})\s*```", cleaned_response, re.DOTALL
        )
        candidates.extend(json_blocks)

        # Method 2: Balanced braces
        brace_count = 0
        start_pos = -1

        for i, char in enumerate(cleaned_response):
            if char == "{":
                if brace_count == 0:
                    start_pos = i
                brace_count += 1
            elif char == "}":
                brace_count -= 1
                if brace_count == 0 and start_pos != -1:
                    candidates.append(cleaned_response[start_pos : i + 1])

        # Method 3: Simple regex fallback
        simple_match = re.search(r"\{.*\}", cleaned_response, re.DOTALL)
        if simple_match:
            candidates.append(simple_match.group(0))

        return candidates

    def _try_parse_json(self, json_str: str) -> dict:
        """Try to parse JSON string, return None if failed"""
        if not json_str or not json_str.strip():
            return None

        try:
            return json.loads(json_str)
        except (json.JSONDecodeError, ValueError):
            return None

    def _basic_json_cleanup(self, json_str: str) -> str:
        """Basic cleanup for common JSON issues"""
        # Remove extra whitespace
        json_str = json_str.strip()

        # Fix common quote issues
        json_str = json_str.replace('"', '"').replace('"', '"')  # Smart quotes
        json_str = json_str.replace(""", "'").replace(""", "'")  # Smart apostrophes

        # Fix trailing commas (simple case)
        json_str = re.sub(r",(\s*[}\]])", r"\1", json_str)

        return json_str

    def _progressive_quote_fix(self, json_str: str) -> str:
        """Progressive fixing of quote and escape issues"""
        # Only escape unescaped backslashes before quotes
        json_str = re.sub(r'(?<!\\)\\(?=")', r"\\\\", json_str)

        # Fix unescaped backslashes in string values (more conservative)
        def fix_string_content(match):
            content = match.group(1)
            # Only escape obvious problematic patterns
            content = re.sub(r"\\(?=[a-zA-Z])", r"\\\\", content)  # \alpha -> \\alpha
            return f'"{content}"'

        json_str = re.sub(r'"([^"]*(?:\\.[^"]*)*)"', fix_string_content, json_str)
        return json_str

    def _extract_fields_with_regex(self, response: str) -> dict:
        """Extract required fields using regex as last resort"""
        logger.warning("Using regex fallback for JSON parsing")

        # Extract detailed_description
        desc_match = re.search(
            r'"detailed_description":\s*"([^"]*(?:\\.[^"]*)*)"', response, re.DOTALL
        )
        description = desc_match.group(1) if desc_match else ""

        # Extract entity_name
        name_match = re.search(r'"entity_name":\s*"([^"]*(?:\\.[^"]*)*)"', response)
        entity_name = name_match.group(1) if name_match else "unknown_entity"

        # Extract entity_type
        type_match = re.search(r'"entity_type":\s*"([^"]*(?:\\.[^"]*)*)"', response)
        entity_type = type_match.group(1) if type_match else "unknown"

        # Extract summary
        summary_match = re.search(
            r'"summary":\s*"([^"]*(?:\\.[^"]*)*)"', response, re.DOTALL
        )
        summary = summary_match.group(1) if summary_match else description[:100]

        return {
            "detailed_description": description,
            "entity_info": {
                "entity_name": entity_name,
                "entity_type": entity_type,
                "summary": summary,
            },
        }

    def _extract_json_from_response(self, response: str) -> str:
        """Legacy method - now handled by _extract_all_json_candidates"""
        candidates = self._extract_all_json_candidates(response)
        return candidates[0] if candidates else None

    def _fix_json_escapes(self, json_str: str) -> str:
        """Legacy method - now handled by progressive strategies"""
        return self._progressive_quote_fix(json_str)

    async def _process_chunk_for_extraction(
        self, chunk_id: str, modal_entity_name: str, batch_mode: bool = False
    ):
        """Process chunk for entity and relationship extraction"""
        chunk_data = await self.text_chunks_db.get_by_id(chunk_id) # 根据chunk_id 得到这里的原始的内容的操作； 
        if not chunk_data:
            logger.error(f"Chunk {chunk_id} not found")
            # 说明前面的一步的写入chunk的操作并没有成功实现，所以无法继续进行关系的抽取的操作； 
            return

        # Create text chunk for vector database
        chunk_vdb_data = {
            chunk_id: {
                "content": chunk_data["content"],
                "full_doc_id": chunk_id,
                "tokens": chunk_data["tokens"],
                "chunk_order_index": chunk_data["chunk_order_index"],
                "file_path": chunk_data["file_path"],
            }
        }

        await self.chunks_vdb.upsert(chunk_vdb_data) # 记录不存在就选择插入，已经有的时候就是更新的操作； 
        # 将其加入到用来进行语义检索的chunks_vdb 当中去； 
        # 进入到语义检索的向量库当中去； 将文本的内容转换为向量的形式，随后保存向量和相应的元信息内容；
        # 保证用户的问题是可以通过语义相似度的形式找到它的 ； 

        pipeline_status = await get_namespace_data("pipeline_status")
        # 当前处理到第几个chunk 最新的日志内容等等；
        pipeline_status_lock = get_pipeline_status_lock()
        # 多个异步的内容同时更新的时候共享的锁的操作； 

        # Prepare chunk for extraction
        chunks = {chunk_id: chunk_data}
        # 包装为符合extract_entities 函数的输入的格式的内容；
        # chunk_results: list[
        #     tuple[
        #         maybe_nodes,
        #         maybe_edges,
        #     ]
        # ]
        # 每个都分别对应了一个chunk 抽取的结果情况；
                

        # Extract entities and relationships
        chunk_results = await extract_entities(
            chunks=chunks,
            global_config=self.global_config,
            pipeline_status=pipeline_status,
            pipeline_status_lock=pipeline_status_lock,
            llm_response_cache=self.hashing_kv,
            # 如果同样的chunk已经做过了相同的抽取的操作，是可以复用LLM的缓存的结果的； 
        )
        # 调用LLM去抽取到其中的实体和关系的内容操作；

        # Add "belongs_to" relationships for all extracted entities
        processed_chunk_results = []
        for maybe_nodes, maybe_edges in chunk_results:
            for entity_name in maybe_nodes.keys():
                if entity_name != modal_entity_name:  # Skip self-relationship
                    # Create belongs_to relationship
                    # 体现或者说表达的是：这些实体内容属于、出现于、或者说是当前的图像/表格/公式所承载的内容的样子；
                    relation_data = {
                        "description": f"Entity {entity_name} belongs to {modal_entity_name}", # 标识现在的这个从属于这个主要的实体的关系；
                        "keywords": "belongs_to,part_of,contained_in",
                        "source_id": chunk_id,
                        "weight": 10.0,
                        "file_path": chunk_data.get("file_path", "manual_creation"),
                    }
                    await self.knowledge_graph_inst.upsert_edge(
                        entity_name, modal_entity_name, relation_data
                    ) # 现在的实体的名字和主实体的名字以及对应的关系数据写入到相应的知识图谱中去；
                    # 写入到知识图谱当中去；作为一条边进行写入的操作； 建立起来对应的图谱连接内容；

                    relation_id = compute_mdhash_id(
                        entity_name + modal_entity_name, prefix="rel-"
                    ) # 计算关系的唯一标识符；
                    relation_vdb_data = {
                        relation_id: {
                            "src_id": entity_name,
                            "tgt_id": modal_entity_name,
                            "keywords": relation_data["keywords"],
                            "content": f"{relation_data['keywords']}\t{entity_name}\n{modal_entity_name}\n{relation_data['description']}",
                            "source_id": chunk_id,
                            "file_path": chunk_data.get("file_path", "manual_creation"),
                        }
                    } # 关系的向量索引 
                    await self.relationships_vdb.upsert(relation_vdb_data)
                    # 关系数据当中也是需要被写入的； 关系数据库的检索内容的操作；

                    # Add to maybe_edges
                    maybe_edges[(entity_name, modal_entity_name)] = [relation_data]

            processed_chunk_results.append((maybe_nodes, maybe_edges))
            # 形成包含补充关系的处理结果，用来返回到上层当中进行进一步的处理操作；
            """  """

        if not batch_mode:
            # 非批处理的操作 ，立刻合并所有的抽取的结果的操作；是否延迟图谱合并的操作；
            # Merge with correct file_path parameter
            file_path = chunk_data.get("file_path", "manual_creation")
            doc_id = chunk_data.get("full_doc_id")
            await merge_nodes_and_edges(
                # chunk_results=chunk_results,
                # 待合并的抽取结果列表：[(实体候选字典, 关系候选字典), ...]，已补充 belongs_to 关系。
                chunk_results=processed_chunk_results,
                # 知识图谱存储：读取已有节点、边，并写入合并后的实体和关系。
                knowledge_graph_inst=self.knowledge_graph_inst,
                # 实体向量库：更新合并后的实体向量索引，支持按语义检索实体。
                entity_vdb=self.entities_vdb,
                # 关系向量库：更新合并后的关系向量索引，支持按语义检索关系。
                relationships_vdb=self.relationships_vdb,
                # 全局配置：提供模型函数、分词器、摘要限制、并发数等合并所需配置。
                global_config=self.global_config,
                # 文档级实体清单：以 doc_id 为键，记录本次合并涉及的实体名称及数量。
                full_entities_storage=self.lightrag.full_entities,
                # 文档级关系清单：以 doc_id 为键，记录本次合并涉及的实体对及数量。
                full_relations_storage=self.lightrag.full_relations,
                # 所属文档 ID：用于登记上述文档级清单，不是当前 chunk 的 ID。
                doc_id=doc_id,
                # 共享流水线状态：记录最新进度、历史日志，并检查是否收到取消请求。
                pipeline_status=pipeline_status,
                # 保护共享流水线状态的锁，协调多个异步任务对状态的访问。
                pipeline_status_lock=pipeline_status_lock,
                # 模型响应缓存：供合并描述时的模型摘要调用复用结果。
                llm_response_cache=self.hashing_kv,
                # 实体来源索引：跟踪每个实体对应的完整来源 chunk ID 列表。
                entity_chunks_storage=self.lightrag.entity_chunks,
                # 关系来源索引：跟踪每条关系对应的完整来源 chunk ID 列表。
                relation_chunks_storage=self.lightrag.relation_chunks,
                # 进度日志中的当前文件序号；这里按单文件调用填写 1，不是 chunk 序号。
                current_file_number=1,
                # 进度日志中的文件总数；这里为 1，不是实体、关系或 chunk 的数量。
                total_files=1,
                # 来源文档路径或引用：本合并函数中用于显示文件进度和日志。
                file_path=file_path,
            )

            # Ensure all storage updates are complete
            await self.lightrag._insert_done()

        return processed_chunk_results


"""  按照图结构+语义向量+证据来源
三个形式保存好对应的关系内容 ； 分别服务于图谱的遍历语义的检索和回答的溯源操作； 
 """

class ImageModalProcessor(BaseModalProcessor):
    """Processor specialized for image content"""

    def __init__(
        self,
        lightrag: LightRAG,
        modal_caption_func,
        context_extractor: ContextExtractor = None,
    ):
        """Initialize image processor

        Args:
            lightrag: LightRAG instance
            modal_caption_func: Function for generating descriptions (supporting image understanding)
            context_extractor: Context extractor instance
        """
        super().__init__(lightrag, modal_caption_func, context_extractor)

    def _encode_image_to_base64(self, image_path: str) -> str:
        """Encode image to base64"""
        try:
            with open(image_path, "rb") as image_file:
                encoded_string = base64.b64encode(image_file.read()).decode("utf-8")
            return encoded_string
        except Exception as e:
            logger.error(f"Failed to encode image {image_path}: {e}")
            return ""

    async def generate_description_only(
        self,
        modal_content,
        content_type: str,
        item_info: Dict[str, Any] = None,
        entity_name: str = None, # 给定的主题的名称信息 entity_name的状态； 
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Generate image description and entity info only, without entity relation extraction.
        Used for batch processing stage 1.

        Args:
            modal_content: Image content to process
            content_type: Type of modal content ("image")
            item_info: Item information for context extraction
            entity_name: Optional predefined entity name

        Returns:
            Tuple of (enhanced_caption, entity_info)
        """
        """ 
        {
            # 解析器提供的字段
            "type": "image",
            "img_path": "/data/images/figure_1.jpg",
            "image_caption": ["图 1：准确率对比"],
            "page_idx": 2,

            # separate_content() 补充的字段 补充的字段内容信息； 
            "_content_list_index": 8,
            "_section_path": "实验结果 > 准确率比较",
            "_neighbor_text": "下面比较两个模型的准确率。",
        }  model content 就是对应的一个item 

        item_info = {
            "page_idx": item.get("page_idx", 0),
            "index": item.get("_content_list_index", i),
            "type": content_type,
        }
                        
          """
        try:
            # Parse image content (reuse existing logic)
            if isinstance(modal_content, str):
                try:
                    content_data = json.loads(modal_content)
                except json.JSONDecodeError:
                    content_data = {"description": modal_content}
            else:
                content_data = modal_content

            image_path = content_data.get("img_path")
            captions = content_data.get(
                "image_caption", content_data.get("img_caption", [])
            )
            footnotes = content_data.get(
                "image_footnote", content_data.get("img_footnote", [])
            ) # 支持对应的两种形式的操作； 
            section_path = content_data.get("_section_path", "")

            # Validate image path
            if not image_path:
                raise ValueError(
                    f"No image path provided in modal_content: {modal_content}"
                )

            # Convert to Path object and check if it exists
            image_path_obj = Path(image_path)
            if not image_path_obj.exists():
                raise FileNotFoundError(f"Image file not found: {image_path}")

            # Extract context for current item
            context = ""
            if item_info:
                context = self._get_context_for_item(item_info)
            # item_info = {
            #     "page_idx": item.get("page_idx", 0),
            #     "index": item.get("_content_list_index", i),
            #     "type": content_type,
            # }根据在原始的位置从其邻居上提取到这个； 

            # Build detailed visual analysis prompt with context
            if context:
                vision_prompt = PROMPTS.get(
                    "vision_prompt_with_context", PROMPTS["vision_prompt"]
                ).format(
                    context=context,
                    section_path=section_path if section_path else "None",
                    entity_name=entity_name
                    if entity_name
                    else "unique descriptive name for this image",
                    image_path=image_path,
                    captions=captions if captions else "None",
                    footnotes=footnotes if footnotes else "None",
                )
            else:
                vision_prompt = PROMPTS["vision_prompt"].format(
                    section_path=section_path if section_path else "None",
                    entity_name=entity_name
                    if entity_name
                    else "unique descriptive name for this image",
                    image_path=image_path,
                    captions=captions if captions else "None",
                    footnotes=footnotes if footnotes else "None",
                )

            # Encode image to base64
            image_base64 = self._encode_image_to_base64(image_path)
            if not image_base64:
                raise RuntimeError(f"Failed to encode image to base64: {image_path}")

            # Call vision model with encoded image
            response = await self.modal_caption_func(
                vision_prompt,
                image_data=image_base64,
                system_prompt=PROMPTS["IMAGE_ANALYSIS_SYSTEM"],
            )

            # Parse response (reuse existing logic)
            enhanced_caption, entity_info = self._parse_response(response, entity_name)
            # entity_info = {
            #     "entity_name": "模型准确率对比图 (image)",
            #     "entity_type": "image",
            #     "summary": "比较模型 A 和模型 B 的准确率。",
            # }  entity_name: 当前这个图片对应的主实体的名字信息； 
            return enhanced_caption, entity_info

        except Exception as e:
            logger.error(f"Error generating image description: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"image_{compute_mdhash_id(str(modal_content))}",
                "entity_type": "image",
                "summary": f"Image content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    async def process_multimodal_content(
        self,
        modal_content,
        content_type: str,
        file_path: str = "manual_creation",
        entity_name: str = None,
        item_info: Dict[str, Any] = None,
        batch_mode: bool = False,
        doc_id: str = None,
        chunk_order_index: int = 0,
    ) -> Tuple[str, Dict[str, Any]]:
        """Process image content with context support""" # 将一个图片记录转换为可检索的文本chunk，保存其图片的实体内容，同时进一步抽取其中的实体和关系等等； 
        try:
            # Generate description and entity info
            enhanced_caption, entity_info = await self.generate_description_only(
                modal_content, content_type, item_info, entity_name
            ) # entity_info 现在描述的是这个图本身的内容； 

            # enhanced_caption = (
            #     "这是一张柱状图，横轴为模型名称，纵轴为准确率。"
            #     "模型 A 的准确率为 85%，模型 B 为 92%。"
            # )

            # entity_info = {
            #     "entity_name": "模型准确率对比图 (image)",
            #     "entity_type": "image",
            #     "summary": "该图展示模型 B 的准确率高于模型 A。",
            # }

            # Build complete image content
            if isinstance(modal_content, str):
                try:
                    content_data = json.loads(modal_content)
                except json.JSONDecodeError:
                    content_data = {"description": modal_content}
            else:
                content_data = modal_content # 其实就是之前的一个对应的item内容； 

            image_path = content_data.get("img_path", "")
            captions = content_data.get(
                "image_caption", content_data.get("img_caption", [])
            )
            footnotes = content_data.get(
                "image_footnote", content_data.get("img_footnote", [])
            ) # 支持的两种不同的形式；
            section_path = content_data.get("_section_path", "")
            neighbor_text = content_data.get("_neighbor_text", "")

            modal_chunk = PROMPTS["image_chunk"].format(
                section_path=section_path if section_path else "None",
                neighbor_text=neighbor_text if neighbor_text else "None",
                image_path=image_path,
                captions=", ".join(captions) if captions else "None",
                footnotes=", ".join(footnotes) if footnotes else "None",
                enhanced_caption=enhanced_caption,
            ) #  图片的来源、上下文信息和视觉分析结果 集中在一起，后续的存储、向量的检索、实体关系的抽取需需要使用到这个；

            return await self._create_entity_and_chunk(
                modal_chunk,
                entity_info,
                file_path,
                batch_mode, # 是否在当前的处理器中执行： merge_nodes_and_edges 的操作；
                doc_id,
                chunk_order_index,
            ) # 对应的第三个位置上为可能的新的节点和可能的新的边的信息；选择是否为在这里merge处理的形式

        except Exception as e:
            logger.error(f"Error processing image content: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"image_{compute_mdhash_id(str(modal_content))}",
                "entity_type": "image",
                "summary": f"Image content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    def _parse_response(
        self, response: str, entity_name: str = None
    ) -> Tuple[str, Dict[str, Any]]:
        """Parse model response"""
        try:
            response_data = self._robust_json_parse(response)

            description = response_data.get("detailed_description", "")
            entity_data = response_data.get("entity_info", {})

            if not description or not entity_data:
                raise ValueError("Missing required fields in response")

            if not all(
                key in entity_data for key in ["entity_name", "entity_type", "summary"]
            ):  # 如果没有完全包含这些我们想要的key的情况下； entity_data 中需要包含这些所有的三个key的状态的；
                raise ValueError("Missing required fields in entity_info")

            entity_data["entity_name"] = (
                entity_data["entity_name"] + f" ({entity_data['entity_type']})"
            )
            if entity_name:
                entity_data["entity_name"] = entity_name

            return description, entity_data

        except (json.JSONDecodeError, AttributeError, ValueError) as e:
            logger.error(f"Error parsing image analysis response: {e}")
            logger.debug(f"Raw response: {response}")
            cleaned = self._strip_thinking_tags(response) # 清除think的标签内容的形式
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"image_{compute_mdhash_id(cleaned)}",
                "entity_type": "image",
                "summary": cleaned[:100] + "..." if len(cleaned) > 100 else cleaned,
            }
            return cleaned, fallback_entity


class TableModalProcessor(BaseModalProcessor):
    """Processor specialized for table content"""

    async def generate_description_only(
        self,
        modal_content,
        content_type: str,
        item_info: Dict[str, Any] = None,
        entity_name: str = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Generate table description and entity info only, without entity relation extraction.
        Used for batch processing stage 1.

        Args:
            modal_content: Table content to process
            content_type: Type of modal content ("table")
            item_info: Item information for context extraction
            entity_name: Optional predefined entity name

        Returns:
            Tuple of (enhanced_caption, entity_info)
        """
        try:
            # Parse table content (reuse existing logic)
            if isinstance(modal_content, str):
                try:
                    content_data = json.loads(modal_content)
                except json.JSONDecodeError:
                    content_data = {"table_body": modal_content}
            else:
                content_data = modal_content

            table_img_path = content_data.get("img_path")
            table_caption = normalize_caption_list(content_data.get("table_caption"))
            table_body = format_table_body(get_table_body(content_data))
            table_footnote = normalize_caption_list(content_data.get("table_footnote"))

            # Extract context for current item
            context = ""
            if item_info:
                context = self._get_context_for_item(item_info)

            # Build table analysis prompt with context
            if context:
                table_prompt = PROMPTS.get(
                    "table_prompt_with_context", PROMPTS["table_prompt"]
                ).format(
                    context=context,
                    entity_name=entity_name
                    if entity_name
                    else "descriptive name for this table",
                    table_img_path=table_img_path,
                    table_caption=table_caption if table_caption else "None",
                    table_body=table_body,
                    table_footnote=table_footnote if table_footnote else "None",
                )
            else:
                table_prompt = PROMPTS["table_prompt"].format(
                    entity_name=entity_name
                    if entity_name
                    else "descriptive name for this table",
                    table_img_path=table_img_path,
                    table_caption=table_caption if table_caption else "None",
                    table_body=table_body,
                    table_footnote=table_footnote if table_footnote else "None",
                )

            # Call LLM for table analysis
            response = await self.modal_caption_func(
                table_prompt,
                system_prompt=PROMPTS["TABLE_ANALYSIS_SYSTEM"],
            )

            # Parse response (reuse existing logic)
            enhanced_caption, entity_info = self._parse_table_response(
                response, entity_name
            )

            return enhanced_caption, entity_info

        except Exception as e:
            logger.error(f"Error generating table description: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"table_{compute_mdhash_id(str(modal_content))}",
                "entity_type": "table",
                "summary": f"Table content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    async def process_multimodal_content(
        self,
        modal_content,
        content_type: str,
        file_path: str = "manual_creation",
        entity_name: str = None,
        item_info: Dict[str, Any] = None,
        batch_mode: bool = False,
        doc_id: str = None,
        chunk_order_index: int = 0,
    ) -> Tuple[str, Dict[str, Any]]:
        """Process table content with context support"""
        try:
            # Generate description and entity info
            enhanced_caption, entity_info = await self.generate_description_only(
                modal_content, content_type, item_info, entity_name
            )

            # Parse table content for building complete chunk
            if isinstance(modal_content, str):
                try:
                    content_data = json.loads(modal_content)
                except json.JSONDecodeError:
                    content_data = {"table_body": modal_content}
            else:
                content_data = modal_content

            table_img_path = content_data.get("img_path")
            table_caption = normalize_caption_list(content_data.get("table_caption"))
            table_body = format_table_body(get_table_body(content_data))
            table_footnote = normalize_caption_list(content_data.get("table_footnote"))

            # Build complete table content
            modal_chunk = PROMPTS["table_chunk"].format(
                table_img_path=table_img_path,
                table_caption=", ".join(table_caption) if table_caption else "None",
                table_body=table_body,
                table_footnote=", ".join(table_footnote) if table_footnote else "None",
                enhanced_caption=enhanced_caption,
            )

            return await self._create_entity_and_chunk(
                modal_chunk,
                entity_info,
                file_path,
                batch_mode,
                doc_id,
                chunk_order_index,
            )

        except Exception as e:
            logger.error(f"Error processing table content: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"table_{compute_mdhash_id(str(modal_content))}",
                "entity_type": "table",
                "summary": f"Table content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    def _parse_table_response(
        self, response: str, entity_name: str = None
    ) -> Tuple[str, Dict[str, Any]]:
        """Parse table analysis response"""
        try:
            response_data = self._robust_json_parse(response)

            description = response_data.get("detailed_description", "")
            entity_data = response_data.get("entity_info", {})

            if not description or not entity_data:
                raise ValueError("Missing required fields in response")

            if not all(
                key in entity_data for key in ["entity_name", "entity_type", "summary"]
            ):
                raise ValueError("Missing required fields in entity_info")

            entity_data["entity_name"] = (
                entity_data["entity_name"] + f" ({entity_data['entity_type']})"
            )
            if entity_name:
                entity_data["entity_name"] = entity_name

            return description, entity_data

        except (json.JSONDecodeError, AttributeError, ValueError) as e:
            logger.error(f"Error parsing table analysis response: {e}")
            logger.debug(f"Raw response: {response}")
            cleaned = self._strip_thinking_tags(response)
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"table_{compute_mdhash_id(cleaned)}",
                "entity_type": "table",
                "summary": cleaned[:100] + "..." if len(cleaned) > 100 else cleaned,
            }
            return cleaned, fallback_entity


class EquationModalProcessor(BaseModalProcessor):
    """Processor specialized for equation content"""

    async def generate_description_only(
        self,
        modal_content,
        content_type: str,
        item_info: Dict[str, Any] = None,
        entity_name: str = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Generate equation description and entity info only, without entity relation extraction.
        Used for batch processing stage 1.

        Args:
            modal_content: Equation content to process
            content_type: Type of modal content ("equation")
            item_info: Item information for context extraction
            entity_name: Optional predefined entity name

        Returns:
            Tuple of (enhanced_caption, entity_info)
        """
        try:
            # Parse equation content (reuse existing logic)
            if isinstance(modal_content, str):
                try:
                    content_data = json.loads(modal_content)
                except json.JSONDecodeError:
                    content_data = {"equation": modal_content}
            else:
                content_data = modal_content

            equation_text, equation_format = get_equation_text_and_format(content_data)

            # Extract context for current item
            context = ""
            if item_info:
                context = self._get_context_for_item(item_info)

            # Build equation analysis prompt with context
            if context:
                equation_prompt = PROMPTS.get(
                    "equation_prompt_with_context", PROMPTS["equation_prompt"]
                ).format(
                    context=context,
                    equation_text=equation_text,
                    equation_format=equation_format,
                    entity_name=entity_name
                    if entity_name
                    else "descriptive name for this equation",
                )
            else:
                equation_prompt = PROMPTS["equation_prompt"].format(
                    equation_text=equation_text,
                    equation_format=equation_format,
                    entity_name=entity_name
                    if entity_name
                    else "descriptive name for this equation",
                )

            # Call LLM for equation analysis
            response = await self.modal_caption_func(
                equation_prompt,
                system_prompt=PROMPTS["EQUATION_ANALYSIS_SYSTEM"],
            )

            # Parse response (reuse existing logic)
            enhanced_caption, entity_info = self._parse_equation_response(
                response, entity_name
            )

            return enhanced_caption, entity_info

        except Exception as e:
            logger.error(f"Error generating equation description: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"equation_{compute_mdhash_id(str(modal_content))}",
                "entity_type": "equation",
                "summary": f"Equation content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    async def process_multimodal_content(
        self,
        modal_content,
        content_type: str,
        file_path: str = "manual_creation",
        entity_name: str = None,
        item_info: Dict[str, Any] = None,
        batch_mode: bool = False,
        doc_id: str = None,
        chunk_order_index: int = 0,
    ) -> Tuple[str, Dict[str, Any]]:
        """Process equation content with context support"""
        try:
            # Generate description and entity info
            enhanced_caption, entity_info = await self.generate_description_only(
                modal_content, content_type, item_info, entity_name
            )

            # Parse equation content for building complete chunk
            if isinstance(modal_content, str):
                try:
                    content_data = json.loads(modal_content)
                except json.JSONDecodeError:
                    content_data = {"equation": modal_content}
            else:
                content_data = modal_content

            equation_text, equation_format = get_equation_text_and_format(content_data)

            # Build complete equation content
            modal_chunk = PROMPTS["equation_chunk"].format(
                equation_text=equation_text,
                equation_format=equation_format,
                enhanced_caption=enhanced_caption,
            )

            return await self._create_entity_and_chunk(
                modal_chunk,
                entity_info,
                file_path,
                batch_mode,
                doc_id,
                chunk_order_index,
            )

        except Exception as e:
            logger.error(f"Error processing equation content: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"equation_{compute_mdhash_id(str(modal_content))}",
                "entity_type": "equation",
                "summary": f"Equation content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    def _parse_equation_response(
        self, response: str, entity_name: str = None
    ) -> Tuple[str, Dict[str, Any]]:
        """Parse equation analysis response with robust JSON handling"""
        try:
            response_data = self._robust_json_parse(response)

            description = response_data.get("detailed_description", "")
            entity_data = response_data.get("entity_info", {})

            if not description or not entity_data:
                raise ValueError("Missing required fields in response")

            if not all(
                key in entity_data for key in ["entity_name", "entity_type", "summary"]
            ):
                raise ValueError("Missing required fields in entity_info")

            entity_data["entity_name"] = (
                entity_data["entity_name"] + f" ({entity_data['entity_type']})"
            )
            if entity_name:
                entity_data["entity_name"] = entity_name

            return description, entity_data

        except (json.JSONDecodeError, AttributeError, ValueError) as e:
            logger.error(f"Error parsing equation analysis response: {e}")
            logger.debug(f"Raw response: {response}")
            cleaned = self._strip_thinking_tags(response)
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"equation_{compute_mdhash_id(cleaned)}",
                "entity_type": "equation",
                "summary": cleaned[:100] + "..." if len(cleaned) > 100 else cleaned,
            }
            return cleaned, fallback_entity


class GenericModalProcessor(BaseModalProcessor):
    """Generic processor for other types of modal content"""

    async def generate_description_only(
        self,
        modal_content,
        content_type: str,
        item_info: Dict[str, Any] = None,
        entity_name: str = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Generate generic modal description and entity info only, without entity relation extraction.
        Used for batch processing stage 1.

        Args:
            modal_content: Generic modal content to process
            content_type: Type of modal content
            item_info: Item information for context extraction
            entity_name: Optional predefined entity name

        Returns:
            Tuple of (enhanced_caption, entity_info)
        """
        try:
            # Extract context for current item
            context = ""
            if item_info:
                context = self._get_context_for_item(item_info)

            # Build generic analysis prompt with context
            if context:
                generic_prompt = PROMPTS.get(
                    "generic_prompt_with_context", PROMPTS["generic_prompt"]
                ).format(
                    context=context,
                    content_type=content_type,
                    entity_name=entity_name
                    if entity_name
                    else f"descriptive name for this {content_type}",
                    content=str(modal_content),
                )
            else:
                generic_prompt = PROMPTS["generic_prompt"].format(
                    content_type=content_type,
                    entity_name=entity_name
                    if entity_name
                    else f"descriptive name for this {content_type}",
                    content=str(modal_content),
                )

            # Call LLM for generic analysis
            response = await self.modal_caption_func(
                generic_prompt,
                system_prompt=PROMPTS["GENERIC_ANALYSIS_SYSTEM"].format(
                    content_type=content_type
                ),
            )

            # Parse response (reuse existing logic)
            enhanced_caption, entity_info = self._parse_generic_response(
                response, entity_name, content_type
            )

            return enhanced_caption, entity_info

        except Exception as e:
            logger.error(f"Error generating {content_type} description: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"{content_type}_{compute_mdhash_id(str(modal_content))}",
                "entity_type": content_type,
                "summary": f"{content_type} content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    async def process_multimodal_content(
        self,
        modal_content,
        content_type: str,
        file_path: str = "manual_creation",
        entity_name: str = None,
        item_info: Dict[str, Any] = None,
        batch_mode: bool = False,
        doc_id: str = None,
        chunk_order_index: int = 0,
    ) -> Tuple[str, Dict[str, Any]]:
        """Process generic modal content with context support"""
        try:
            # Generate description and entity info
            enhanced_caption, entity_info = await self.generate_description_only(
                modal_content, content_type, item_info, entity_name
            )

            # Build complete content
            modal_chunk = PROMPTS["generic_chunk"].format(
                content_type=content_type.title(),
                content=str(modal_content),
                enhanced_caption=enhanced_caption,
            )

            return await self._create_entity_and_chunk(
                modal_chunk,
                entity_info,
                file_path,
                batch_mode,
                doc_id,
                chunk_order_index,
            )

        except Exception as e:
            logger.error(f"Error processing {content_type} content: {e}")
            # Fallback processing
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"{content_type}_{compute_mdhash_id(str(modal_content))}",
                "entity_type": content_type,
                "summary": f"{content_type} content: {str(modal_content)[:100]}",
            }
            return str(modal_content), fallback_entity

    def _parse_generic_response(
        self, response: str, entity_name: str = None, content_type: str = "content"
    ) -> Tuple[str, Dict[str, Any]]:
        """Parse generic analysis response"""
        try:
            response_data = self._robust_json_parse(response)

            description = response_data.get("detailed_description", "")
            entity_data = response_data.get("entity_info", {})

            if not description or not entity_data:
                raise ValueError("Missing required fields in response")

            if not all(
                key in entity_data for key in ["entity_name", "entity_type", "summary"]
            ):
                raise ValueError("Missing required fields in entity_info")

            entity_data["entity_name"] = (
                entity_data["entity_name"] + f" ({entity_data['entity_type']})"
            )
            if entity_name:
                entity_data["entity_name"] = entity_name

            return description, entity_data

        except (json.JSONDecodeError, AttributeError, ValueError) as e:
            logger.error(f"Error parsing {content_type} analysis response: {e}")
            logger.debug(f"Raw response: {response}")
            cleaned = self._strip_thinking_tags(response)
            fallback_entity = {
                "entity_name": entity_name
                if entity_name
                else f"{content_type}_{compute_mdhash_id(cleaned)}",
                "entity_type": content_type,
                "summary": cleaned[:100] + "..." if len(cleaned) > 100 else cleaned,
            }
            return cleaned, fallback_entity




# 在不同的阶段保存的是不同的形态的数据内容： 
# 解析复用 语义检索 指示图谱的查询 多模态问答和错误的回复都是可以正常工作的； 

# 文本的内容转换为-》chunk 向量 实体 关系等等 
# 图片 表格 公式 转换为上下文+VLM/LLM描述的内容 
#  多模态的chunk 向量 实体 关系等待呢给

# 文档库 向量库 知识图谱 状态库 等等 

# 文本语义+实体+关系的形式联合召回需要的内容； 


# 入库的时候根据page_index idx 找到上下文的内容； 

# full_docs 整个的文档的内容
# text_chunks 每个文本/多模态描述的chunk 的原文和元数据内容  回取到原始的证据文本内容； 
# chunks_vdb chunk 入库的时候 按照语义检索到相关的需要的内容


# full_docs 
# text_chunks 
# chunks_vdb
# entities_vdb 
# relationship_vdb 
# chunk_entity_realtion_graph 
# entity_chunks 
# realtion_chunks 
# full_entities
# full_relations 
# doc_status 
# parse_cache 
# llm_response_cache 
# multimodal_status_cache  

# parse_cache 
# 根据文件的路径，文件的修改的时间，文件的内容hash parse parse_method backend 等相关的解析的参数内容； 
# 生成cache_key 读取其中的内容 
# 如果是已经存在的直接返回 content_list 和 doc_id 的内容； 
# 跳过了minerU的解析的操作； 

# 没有命中/文件变化/配置变化的时候需要MinerU 重新进行解析的操作；

# Paerse 解析操作：生成文件系统的解析产物内容； 
# output/
# └── thesis_xxx/
#     └── thesis/
#         └── hybrid_auto/
#             ├── images/
#             ├── full.md
#             ├── content_list_v2.json
#             └── content_list.json
# 默认的情况下是这样的； 

# 生成Content_list + doc_id 并且将其写入到parse_cache 当中； 

# 分流：此时尚未写入到LightRAG 内容库当中去； 
# text_content,multimodal_items = seperate_content(content_list) 
# 分别得对应的文本分支和多模态分支的内容； 

# 文本入库：首次由LightRAG去创建文本状态doc_status内容； 

# await insert_text_content(
#     self.lightrag,
#     input=text_content,
#     ids=doc_id,
# ) 

# 随后LightRAG 处理文本的内容，将会依次按照下面的顺序去执行下面的存储的操作： 
#     full_docs: 每个doc_id对应的全文或者是文档级别的内容 
#     text_chunks: 全文切分得到的文本chunk
#     chunks_vdb: 文本chunk的向量索引
#     doc_status: 文档初始状态，chunk信息等等内容； 
#     llm_response_cache: 文本chunk的实体/关系抽取的LLM结果，乳沟启用缓存
#     文本和实体/关系的抽取的结果内容如果是启用缓存的内容的时候； 


# 有文本的时候，LightRAG的ainsert（）函数将会创建号对应的doc_status[] 内容用来记录好文本处理的状态内容；


# 因此，RAGAnything并不会在这里提前自己创建这个doc_status 
# 只有在没有文本的分支内容是存在的时候，RAGAnything才会自动去创建这里的内容来替代，lightrag这部分的工作内容； 


# 文本实体和关系抽取：写入到图谱和索引的内容当中去； 
# LightRAG针对每个chunk都进行实体和关系的抽取的操作； 

# chunk_entity_relation_graph: 文本实体关系合并的时候 图谱实体的节点合并的时候
# 文本实体关系合并的时候； 
# 实体合并的时候 关系合并的时候 
# 文档级别的试题汇总和关系汇总的时候； 
# 纯文本和RAG+知识图谱的内容就算是构建完成了的； 


# 多模态描述生成：主要使用模型，通常并不使用图谱的内容； 

# 原始的媒体内容+page_idx对应的同业的内容+相邻的页面的文本的内容

# 给到对应的Image/Table/Euqation Modal Processor 当中 

# 通过VLM llm

# 生成和其对应好的 description+entity_info 的内容； 

# 首先将这里的内容保存在内存当中去； 
#     multimodal_data_list 
#     lightrag_chunks 
#     chunk_results 

# 等待后续的统一的写入的操作； 

# 随后多模态的内容写入到 text_chunks/chunks_vdb 主要是多模态的内容的描述的文本进入到其中； 


# 多模态主实体和关系入库：更新图谱相关的全部的存储的内容； 
# 保存每个多模态内容得主实体

# 从多模态描述当中去取得更多的实体，关系 

# 额外补充belong text_content

# 批量合并到LightRAG的图谱内容当中； 

# 这个过程将会更新很多的内容； 
# chunk_entity_relation_graph
# entities_vdb
# relationships_vdb
# entity_chunks
# relation_chunks
# full_entities
# full_relations


# 首先在文本解读按写一批的文本关系
# 随后在在多模态处理阶段写另一批的关系和内容； 

# 文本状态和多模态的状态全都写好了之后 我们开始更新对应的doc_status当中的内容信息； 

# {
#     "status": "processed",
#     "chunks_count": 5,
#     "chunks_list": [
#         "chunk-text-1",
#         "chunk-text-2",
#         "chunk-image-1",
#         "chunk-table-1",
#         "chunk-equation-1",
#     ],
#     "multimodal_processed": True,
#     "updated_at": "...",
# }


# 用户问题
#   ↓
# llm_response_cache
#   ├─ 命中关键词 / 查询结果缓存 → 直接复用
#   └─ 未命中 → LLM 提取查询关键词
#   ↓
# entities_vdb
#   → 找 “RAGAnything”“Traditional RAG”等相关实体
#   ↓
# relationships_vdb
#   → 找 “性能比较”“延迟”“outperforms”等相关关系
#   ↓
# chunk_entity_relation_graph
#   → 读取实体节点、关系边、扩展邻居
#   ↓
# entity_chunks / relation_chunks
#   → 找回支撑实体或关系的 chunk ID
#   ↓
# text_chunks
#   → 取回这些 chunk 的原始证据文本
#   ↓
# chunks_vdb
#   → 额外按问题语义直接找相似 chunk
#   ↓
# 最终上下文
#   → 实体 + 关系 + 证据 chunk
#   ↓
# LLM 生成回答
#   ↓
# llm_response_cache
#   → 缓存此次关键词和最终回答



# 实体向量+关系向量+chunk向量 

# RAGAnything的核心的点并不是存储一份知识内容，
# 而是选择将知识转换为可以于语义检索可以回复处理的状态的多层的索引系统； 

# 可以追溯、可以按照关系检索、可以恢复处理的状态的； 
# 多层的索引系统的形式； 

