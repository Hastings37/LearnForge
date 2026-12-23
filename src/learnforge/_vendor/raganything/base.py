from enum import Enum


class DocStatus(str, Enum):
    """Document processing status"""

    READY = "ready"
    HANDLING = "handling"
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


# 基本的情况为： 
# RAGAnything dataclass
# QueryMixin 查询 
# ProcessorMixin 解析 提取 状态 多模态索引 
# BatchMixin 文件夹和批量的任务处理
# RagAnythingConfig 配置 dataclass、环境变量、兼容字段 
# LightRAG  进行KV Vector Graph DocStatus Query
# Parser MinerU Docling PadleOCR Custom
# ContextExtractor 
# model_processors  
#     ImageModelProcessor 
#     TableModelProcessor 
#     EquationModelProcessor 
#     AudioModelProcessor
    # VideoModelProcessor
    # GenericModelProcessor

# CallBackManager 生命周期时间 指标 线程安全分发 



# 文本： 
#  type: 
#     text
#     text_level 
# page_idx 


# 图像 ：
# type
# image_path 
# image_caption 
# image_footnote 
# page_idx 

# 表格： 
# type
# table body
# table caption
# page_idx 

# 公式：
# type
# text 
# text_format
# page_idx  


# paf内容是通过 MinerU解析的 同时docx是通过 Docling解析的 
# 解析为 content_list之后： List[dict] 这样的格式的内容； 
# 修改的内容是这样的

# 随后的 seperate_context() 将文本合并为纯文本随后交给LightRAG进行文本的切块的操作； 
# Embedding 检索等等相关的操作内容； 检索索引等等 

# image tabel equaltion  audio video 交给对应的modalprocessor 
# 生成对应的描述内容  实体 关系和可以检索的chunk内容； 

# 将变化集中在边界当中，而不是让变化扩散到整个的系统当中去； 


# # working_dir 知识库和缓存提供一个稳定的落盘的位置地址；  


# 文档经过解析和分流的操作了之后： 
# 转换为chunks 随后变成文本块库 向量库 知识图谱内容 最后进行查询和生成的操作； 

# text_chunks chunk_id 原始的格式化之后的文本内容给 token数量  文档的id 顺序内容 等等 
# 读回可读的原文证据内容； 

# chunks_vdb  chunk的向量和检索的metadata  根据用户的问题进行 语义相似程度的检索； 

# entities_vdb 实体的名称 类型 描述的向量内容给 根据问题去找到相关的实体内容； 

# relationships_vdb 实体之间的关系描述的向量  根据问题去找到相关的关系内容； 

# chunk_entity_relation_graph 实体节点和边 

# doc_status 文档的处理的状态 chunk list 错误的相关的信息内容等等； 

# file_entities 

# file_realtionships 

# llm_response_cache   部分LLM调用或者是查询的结果内容  减少模型重复调用的成本情况； 

