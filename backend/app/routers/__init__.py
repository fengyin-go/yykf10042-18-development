"""业务路由汇总：灯检导入工作流路由在前（含更具体的路径），通用资源路由在后。"""
from __future__ import annotations

from app.routers import light_workflow, resource

ROUTERS = [light_workflow, resource]
