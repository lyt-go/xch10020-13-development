"""稳定水面标高回执领域服务：按孔口标高基准换算并固化快照。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.domain.water_level import (
    WaterLevelRuleError,
    active_datum,
    convert_observation,
    find_datum,
    find_receipt,
    hole_of,
    project_of,
    receipt_number,
)
from app.services.base import BaseModuleService
from app.store import store


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class StableWaterReceiptService(BaseModuleService):
    MODULE = "stable_water_receipt"
    ENTITY = "稳定水面回执"
    OPERATION_TERM = "出具回执"
    ACTION_HOLD = None
    RELATED_MODULES = ["groundwater_obs", "collar_datum", "borehole_record"]
    LIST_FIELDS = [
        "回执编号", "观测记录编号", "钻孔编号", "所属项目",
        "稳定埋深", "孔口标高基准编号", "孔口标高", "稳定水面标高",
        "出具时间", "备注说明",
    ]
    # 回执是换算结果的快照，只能由水文观测复测或本服务动作生成，不能凭空登记。
    REQUIRED_FIELDS = ["回执编号", "观测记录编号"]
    STATUS_ORDER = ["待出具", "已出具", "已重算", "已作废"]
    ACTION_RULES = {
        "出具回执": "已出具",
        "按新基准重算": "已重算",
        "作废回执": "已作废",
    }
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return None, ["回执只能由水文观测复测或回执动作生成，不支持直接登记"]

    def get_by_number(self, number: str) -> dict[str, Any] | None:
        return find_receipt(store.rows(self.MODULE), number)

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any],
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", None
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", None
        if action == "作废回执":
            entry["status"] = "已作废"
            entry["pending"] = False
            return entry, "稳定水面回执已作废", None
        if action not in ("出具回执", "按新基准重算"):
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", None
        if action == "按新基准重算" and entry.get("status") not in ("已出具", "已重算"):
            return None, f"回执 {receipt_number(entry)} 尚未出具，不能按新基准重算", None

        observation = store.find(
            "groundwater_obs", int(entry.get("观测记录编号") or 0)
        )
        if observation is None:
            return None, f"回执 {receipt_number(entry)} 关联的水文观测记录不存在", None
        if str(observation.get("status") or "") != "已确认":
            return None, (
                f"水文观测记录 {observation.get('id')} 尚未确认，不能出具稳定水面标高回执"
            ), None

        datums = store.rows("collar_datum")
        boreholes = store.rows("borehole_record")
        datum_no = values.get("基准编号")
        if datum_no is None and action == "按新基准重算":
            datum_no = entry.get("孔口标高基准编号")
            if datum_no and find_datum(datums, str(datum_no)) is None:
                datum_no = None
        if datum_no is None:
            active = active_datum(datums, project_of(observation), hole_of(observation))
            datum_no = active.get("基准编号") if active else None

        try:
            conversion = convert_observation(
                observation,
                datums=datums,
                boreholes=boreholes,
                datum_no=datum_no,
                collar_elevation=values.get("孔口标高"),
            )
        except WaterLevelRuleError as error:
            return None, str(error), None

        if entry.get("status") in ("已出具", "已重算") and action == "出具回执":
            return None, (
                f"回执 {receipt_number(entry)} 已出具，请按新基准重算而不是重复出具"
            ), None

        stamp = now_text()
        entry.update(
            {
                "所属项目": conversion.project,
                "钻孔编号": conversion.hole,
                "稳定埋深": conversion.depth_text,
                "孔口标高基准编号": conversion.benchmark.datum_no,
                "孔口标高": conversion.benchmark.collar_elevation,
                "基准测量时间": conversion.benchmark.measurement_time,
                "基准来源": conversion.benchmark.source,
                "实际孔深": conversion.hole_depth_text,
                "稳定水面标高": conversion.stable_elevation,
                "出具时间": stamp,
                "status": self.ACTION_RULES[action],
                "pending": False,
                "abnormal": False,
            }
        )
        if remark:
            entry["备注说明"] = remark
        if action == "按新基准重算":
            entry["重算时间"] = stamp

        observation["回执编号"] = receipt_number(entry)
        observation["稳定水面标高"] = conversion.stable_elevation
        observation["孔口标高基准编号"] = conversion.benchmark.datum_no

        message = (
            f"已按基准 {conversion.benchmark.datum_no or '孔口标高'} "
            f"{conversion.benchmark.collar_elevation} 米换算："
            f"稳定埋深 {conversion.depth_text} 米 → 稳定水面标高 "
            f"{conversion.stable_elevation} 米"
        )
        return entry, message, {"换算": conversion.as_dict()}
