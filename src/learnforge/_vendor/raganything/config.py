"""
Configuration classes for RAGAnything

Contains configuration dataclasses with environment variable support
"""


	# 配置 dataclass、环境变量、兼容字段


from dataclasses import dataclass, field
from typing import List
from lightrag.utils import get_env_value


@dataclass # 自动构建对应的初始化、赋值方法； 
class RAGAnythingConfig:
    """Configuration class for RAGAnything with environment variable support"""

    # Directory Configuration
    # ---
    working_dir: str = field(default=get_env_value("WORKING_DIR", "./rag_storage", str))
    """Directory where RAG storage and cache files are stored."""

    # Parser Configuration
    # ---
    parse_method: str = field(default=get_env_value("PARSE_METHOD", "auto", str))
    """Default parsing method for document parsing: 'auto', 'ocr', or 'txt'."""
    # 原生的电子pdf 适合txt 速度是最快的 ocr 扫描的pdf 文字无法提取到的时候使用的是将页面作为图像识别文字的操作

    parser_output_dir: str = field(default=get_env_value("OUTPUT_DIR", "./output", str))
    """Default output directory for parsed content."""
    # 存放的是解析过程中的中间的结果内容 项目的复杂程度完全比不了nanobot的复杂的程度的啊


    parser: str = field(default=get_env_value("PARSER", "mineru", str))
    """Parser selection: 'mineru', 'docling', or 'paddleocr'."""

    display_content_stats: bool = field(
        default=get_env_value("DISPLAY_CONTENT_STATS", True, bool)
    )
    """Whether to display content statistics during parsing."""

    # Multimodal Processing Configuration
    # ---
    enable_image_processing: bool = field(
        default=get_env_value("ENABLE_IMAGE_PROCESSING", True, bool)
    )
    """Enable image content processing."""

    enable_table_processing: bool = field(
        default=get_env_value("ENABLE_TABLE_PROCESSING", True, bool)
    )
    """Enable table content processing."""

    enable_equation_processing: bool = field(
        default=get_env_value("ENABLE_EQUATION_PROCESSING", True, bool)
    )
    """Enable equation content processing."""

    enable_audio_processing: bool = field(
        default=get_env_value("ENABLE_AUDIO_PROCESSING", False, bool)
    )
    """Enable audio content processing. Requires optional 'audio' dependencies
    (``pip install raganything[audio]``); disabled by default."""

    enable_video_processing: bool = field(
        default=get_env_value("ENABLE_VIDEO_PROCESSING", False, bool)
    )
    """Enable video content processing. Requires optional 'video' dependencies
    (``pip install raganything[video]``); disabled by default."""

    # Batch Processing Configuration
    # ---
    max_concurrent_files: int = field(
        default=get_env_value("MAX_CONCURRENT_FILES", 1, int)
    )
    """Maximum number of files to process concurrently."""

    supported_file_extensions: List[str] = field(
        default_factory=lambda: [
            x.strip()
            for x in get_env_value(
                "SUPPORTED_FILE_EXTENSIONS", # key
                ".pdf,.jpg,.jpeg,.png,.bmp,.tiff,.tif,.gif,.webp,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.txt,.md,.mp3,.wav,.flac,.m4a,.ogg,.wma,.aac,.opus,.mp4,.mov,.webm,.avi,.mkv,.flv,.wmv,.m4v",
                # default 内容i
                str, # 希望返回的类型是那个； 
            ).split(",") # 按照中间的 , 分割开来
             # 随后去除前面和后面的空格或者是换行的内容即可； 
        ]
    )
    """List of supported file extensions for batch processing."""

    recursive_folder_processing: bool = field(
        default=get_env_value("RECURSIVE_FOLDER_PROCESSING", True, bool)
    )
    """Whether to recursively process subfolders in batch mode."""

    # Context Extraction Configuration
    # ---
    context_window: int = field(default=get_env_value("CONTEXT_WINDOW", 1, int))
    """Number of pages/chunks to include before and after current item for context."""

    context_mode: str = field(default=get_env_value("CONTEXT_MODE", "page", str))
    """Context extraction mode: 'page' for page-based, 'chunk' for chunk-based."""
    # page_based 在处理pdf当中的一个图片、表格、或者公式的相关的内容的时候，使用“所在页面和其相邻的页面的文本”作为其上下文的内容； 
    # context-window 也就是其上下页面当中的数量情况了；

    max_context_tokens: int = field(
        default=get_env_value("MAX_CONTEXT_TOKENS", 2000, int)
    )
    """Maximum number of tokens in extracted context."""

    include_headers: bool = field(default=get_env_value("INCLUDE_HEADERS", True, bool))
    """Whether to include document headers and titles in context."""

    include_captions: bool = field(
        default=get_env_value("INCLUDE_CAPTIONS", True, bool)
    )
    """Whether to include image/table captions in context."""

    context_filter_content_types: List[str] = field(
        default_factory=lambda: [
            x.strip()
            for x in get_env_value("CONTEXT_FILTER_CONTENT_TYPES", "text", str).split(
                ","
            )
        ]
    ) # 构建辅助上下文的来源的filter的过滤器  self._extract_text_from_item(item) 
    # 加入image和table 之后提取器提取的还是其中的文本的信息来构建的上下文的形式而不是全都加入进去这样的； 

    # 入库的时候处理对应的图片、表格、公式等相关的内容 
    # PDF 
    # 首先parser 解析其版面内容 
    # 为每个内容标记 page_idx 和 context_list 当中的位置内容 
    # RAGAnything 处理图片/表格/公式的内容的时候
    # 根据page_idx 提取所在的页面和相邻的文本的内容 
    # 将上下文和图片/表格一起给到模型
    # 生成描述并且入库处理；

    """Content types to include in context extraction (e.g., 'text', 'image', 'table')."""

    content_format: str = field(default=get_env_value("CONTENT_FORMAT", "minerU", str))
    """Default content format for context extraction when processing documents."""

    # Path Handling Configuration
    # ---
    use_full_path: bool = field(default=get_env_value("USE_FULL_PATH", False, bool))
    """Whether to use full file path (True) or just basename (False) for file references in LightRAG."""

    def __post_init__(self):
        """Post-initialization setup for backward compatibility"""
        # Support legacy environment variable names for backward compatibility
         
        # 这里的内容在初始化之后自动执行操作
        # self.parse_method 解析的方法配置兼容原始的版本
    
        legacy_parse_method = get_env_value("MINERU_PARSE_METHOD", None, str)
        if legacy_parse_method and not get_env_value("PARSE_METHOD", None, str):
            self.parse_method = legacy_parse_method
            import warnings

            warnings.warn(
                "MINERU_PARSE_METHOD is deprecated. Use PARSE_METHOD instead.",
                DeprecationWarning,
                stacklevel=2,
            )

    @property # 那是静态的方法，这里的还是需要对象进行调用的但是其并不需要 () 区别于传统的方法内容来说； 
    def mineru_parse_method(self) -> str:
        """
        Backward compatibility property for old code.

        .. deprecated::
           Use `parse_method` instead. This property will be removed in a future version.
        """
        import warnings

        warnings.warn(
            "mineru_parse_method is deprecated. Use parse_method instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.parse_method

    @mineru_parse_method.setter # 写入到旧的属性值的时候； 
    def mineru_parse_method(self, value: str):
        """Setter for backward compatibility"""
        import warnings

        warnings.warn(
            "mineru_parse_method is deprecated. Use parse_method instead.",
            DeprecationWarning,
            stacklevel=2, # 让警告的信息指向的是外部读写旧的属性的哪一行的内容
        )
        self.parse_method = value
