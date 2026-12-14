"""GeoLab Web 工作台（Phase 4.1）。

通过 Chrome / Edge 访问的本地 Web 工作台：整合 3C–3H 全部成果，
基于 Trame + PyVista（VTK）提供三维地质模型、块体模型、资源评价与
钻孔数据浏览。只读展示已有成果，不创建虚假数据。
"""

__version__ = "0.4.1"

__all__ = [
    "__version__",
    "Artifact",
    "ArtifactRegistry",
    "ProjectService",
    "AppState",
]
