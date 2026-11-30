"""孔口标高基准领域服务：本项目同孔的标高基准登记、确认和补录。"""
from __future__ import annotations

from typing import Any

from app.domain.water_level import (
    WaterLevelRuleError,
    decimal_text,
    hole_of,
    parse_decimal,
    project_of,
)
from app.services.base import BaseModuleService
from app.services.stable_water_receipt import now_text
from app.store import store


class CollarDatumService(BaseModuleService):
    MODULE = "collar_datum"
    ENTITY = "孔口标高记录"
    OPERATION_TERM = "确认基准"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "基准编号", "所属项目", "钻孔编号", "孔口标高",
        "测量时间", "测量来源", "备注说明",
    ]
    REQUIRED_FIELDS = ["基准编号", "所属项目", "钻孔编号", "孔口标高"]
    EXTRA_FIELDS = ["确认时间"]
    STATUS_ORDER = ["待确认", "已确认", "已补录", "已作废"]
    ACTION_RULES = {
        "确认基准": "已确认",
        "标记补录": "已补录",
        "作废基准": "已作废",
    }
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        try:
            if values.get("孔口标高") not in (None, ""):
                values = {
                    **values,
                    "孔口标高": decimal_text(
                        parse_decimal(values.get("孔口标高"), "孔口标高")
                    ),
                }
        except WaterLevelRuleError as error:
            return None, [str(error)]
        return super()._create_entry(values)

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any],
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
        current = store.find(self.MODULE, entry_id)
        if current is not None and current.get("status") == "已确认":
            if action == "标记补录":
                return None, (
                    f"基准 {current.get('基准编号')} 已确认起用，不能退回补录；"
                    "请先作废再补录新的孔口修正"
                ), None
        entry, message, data = super()._run_action(entry_id, action, values, remark)
        if entry is None:
            return None, message, data
        if action == "确认基准":
            entry["确认时间"] = now_text()
            project, hole = project_of(entry), hole_of(entry)
            replaced = []
            for other in store.rows(self.MODULE):
                if other["id"] == entry["id"]:
                    continue
                if other.get("status") != "已确认":
                    continue
                if (
                    project_of(other).casefold() == project.casefold()
                    and hole_of(other).casefold() == hole.casefold()
                ):
                    other["status"] = "已作废"
                    other["pending"] = False
                    replaced.append(other.get("基准编号"))
            if replaced:
                message += f"，同孔原基准 {'、'.join(replaced)} 已作废"
                data = {"被替换基准": replaced}
            return entry, message, data
        if action == "标记补录":
            entry["pending"] = True
        return entry, message, data
