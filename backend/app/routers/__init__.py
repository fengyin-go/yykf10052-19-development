"""业务路由汇总：专用候选路由在前，通用资源路由在后按模块 key 分派。"""
from app.routers import candidates, resource

# 顺序即匹配顺序：/api/certificate/candidates 等专用路径必须先于
# 通用的 /api/{module}/{entry_id} 整数路径注册。
ROUTERS = [candidates, resource]
