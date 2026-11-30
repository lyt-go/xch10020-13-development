"""水文观测领域服务：确认实测埋深时固化稳定水面标高回执。"""
from __future__ import annotations

from typing import Any

from app.domain.water_level import (
    WaterLevelRuleError,
    convert_observation,
    find_receipt,
    hole_of,
    next_id,
    project_of,
    receipt_number,
)
from app.services.base import BaseModuleService
from app.services.stable_water_receipt import now_text
from app.store import store


class GroundwaterObsService(BaseModuleService):
    MODULE = "groundwater_obs"
    ENTITY = "水文记录"
    OPERATION_TERM = "确认记录"
    ACTION_HOLD = None
    RELATED_MODULES = ["stable_water_receipt", "collar_datum", "borehole_record"]
    LIST_FIELDS = [
        "钻孔编号", "所属项目", "初见水位", "稳定水位", "稳定埋深", "稳定水面标高",
        "孔口标高基准编号", "回执编号", "观测日期", "观测时间", "水温数据",
        "观测人", "水位状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["钻孔编号", "初见水位", "稳定水位"]
    STATUS_ORDER = ["待观测", "已观测", "已确认", "异常水位"]
    ACTION_RULES = {"确认记录": "已观测", "复测水位": "已确认", "标记异常": "异常水位"}
    NEGATIVE_ACTIONS = []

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
        if action != "复测水位":
            return super()._run_action(entry_id, action, values, remark)

        if action != "复测水位":
            return super()._run_action(entry_id, action, values, remark)

        # 复测时允许同时带上本次采用的基准；不改历史回执，换算只取本项目同孔。
        for field in ("稳定埋深", "观测时间", "稳定水位"):
            if values.get(field) not in (None, ""):
                entry[field] = values[field]
        if remark:
            entry["备注说明"] = remark

        datums = store.rows("collar_datum")
        boreholes = store.rows("borehole_record")
        try:
            conversion = convert_observation(
                entry,
                datums=datums,
                boreholes=boreholes,
                datum_no=values.get("基准编号"),
                collar_elevation=values.get("孔口标高"),
            )
        except WaterLevelRuleError as error:
            return None, str(error), None

        receipts = store.rows("stable_water_receipt")
        stamp = now_text()
        previous_no = str(entry.get("回执编号") or "").strip()
        new_id = next_id(receipts)
        receipt: dict[str, Any] = {
            "id": new_id,
            "回执编号": f"SW-{new_id:04d}",
            "观测记录编号": entry["id"],
            "出具时间": stamp,
            "status": "已出具",
            "pending": False,
            "abnormal": False,
        }
        receipt.update(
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
                "备注说明": remark or "",
            }
        )
        if previous_no:
            receipt["原回执编号"] = previous_no
            old = find_receipt(receipts, previous_no)
            if old is not None:
                # 旧回执保留原基准和原读数，只标记已被哪份回执替换。
                old["被替换回执编号"] = receipt["回执编号"]
                old["status"] = "已重算"
                old["pending"] = False
        receipts.append(receipt)

        entry["复测时间"] = stamp
        entry["所属项目"] = conversion.project
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["回执编号"] = receipt_number(receipt)
        entry["稳定水面标高"] = conversion.stable_elevation
        entry["孔口标高基准编号"] = conversion.benchmark.datum_no

        message = (
            f"已按基准 {conversion.benchmark.datum_no or '孔口标高'} "
            f"{conversion.benchmark.collar_elevation} 米复测："
            f"稳定埋深 {conversion.depth_text} 米 → 稳定水面标高 "
            f"{conversion.stable_elevation} 米，回执 {receipt_number(receipt)}"
        )
        return entry, message, {
            "回执": receipt,
            "原回执编号": previous_no or None,
            "换算": conversion.as_dict(),
            "所属项目": conversion.project,
            "钻孔编号": conversion.hole,
            "基准编号": conversion.benchmark.datum_no,
            "项目": project_of(entry),
            "孔号": hole_of(entry),
        }
