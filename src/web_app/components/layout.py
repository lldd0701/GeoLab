"""components：应用外壳（trame vuetify3 单页布局 + 侧栏导航）。

所有组件（含 VTK 三维视图）都在本布局上下文内创建，保证 trame 的
当前服务器上下文正确绑定。content_builder 在本上下文中被调用，
返回 {view_key: [widgets]}。

注意：trame 3.13 的全部组件构造签名均为 (children=None, **kwargs)，
子组件一律通过 children=[...] 关键字传入。
"""

from __future__ import annotations

from typing import Callable

from trame.ui.vuetify3 import SinglePageWithDrawerLayout
from trame.widgets import vuetify3 as v3

MENU_ITEMS = [
    ("dashboard", "mdi-view-dashboard", "Dashboard", "项目总览"),
    ("geological", "mdi-terrain", "3D 地质模型", "地层/钻孔/图层/剖切"),
    ("block", "mdi-grid", "Block Model", "块体网格/品位/查询"),
    ("resource", "mdi-chart-box", "Resource Evaluation", "吨位/品位/边界品位"),
    ("drillholes", "mdi-database", "Drillhole Data", "钻孔/化验/QA/QC"),
    ("ingestion", "mdi-cloud-upload", "Data Ingestion",
     "CSV 上传/监控/审核"),
    ("model_update", "mdi-sync", "Model Updates", "模型更新/版本/差异"),
    ("assistant", "mdi-robot", "AI Assistant", "自然语言对话/工具调用"),
    ("tools", "mdi-robot-outline", "AI 工具注册表", "固定工具接口"),
]


def build_shell(server, content_builder: Callable[[], dict[str, list]]):
    """构建应用外壳。返回 (layout, content_widgets)。

    所有页面内容包在 VTabsWindow/VTabItem 里，由 active_view 状态控制
    只挂载当前页面；否则全部页面（含三维画布）会纵向堆叠，
    把可视内容挤出视口。
    """
    with SinglePageWithDrawerLayout(server) as layout:
        layout.title.set_text("GeoLab")
        with layout.toolbar:
            v3.VAppBarTitle(children=["GeoLab — 三维地质建模工作台"],
                            style="font-weight:600;")
            v3.VSpacer()
            v3.VChip(children=["localhost · 127.0.0.1"], size="small",
                     color="secondary")
            v3.VBtn(icon="mdi-theme-light-dark", click=(
                "app_theme = app_theme === 'dark' ? 'light' : 'dark'"))
        with layout.drawer:
            with v3.VList(density="compact", nav=True):
                for key, icon, title, sub in MENU_ITEMS:
                    v3.VListItem(
                        title=title, subtitle=sub, prepend_icon=icon,
                        value=key,
                        active=("active_view === '%s'" % key,),
                        # 纯客户端表达式：字符串直接作为 JS 事件体
                        click=("active_view = '%s'" % key),
                    )
        with layout.content:
            # content_builder 负责在 VTabsWindow/VTabsWindowItem 上下文内构建
            # 各页面，保证每个页面的根组件挂到对应 TabItem（只挂载激活页，
            # 避免全部页面纵向堆叠、三维画布无约束膨胀挤出视口）。
            pages = content_builder()
    return layout, pages
