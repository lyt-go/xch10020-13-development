"""钻孔终孔移交领域服务：核对已确认水文回执、基准和待补核测量。"""
from __future__ import annotations

from typing import Any

from app.domain.water_level import (
    HandoverContext,
    WaterLevelRuleError,
    build_handover_context,
    handover_number,
    hole_of,
    next_id,
    project_of,
)
from app.services.base import BaseModuleService
from app.services.stable_water_receipt import now_text
from app.store import store


class BoreholeHandoverService(BaseModuleService):
    MODULE = "borehole_handover"
    ENTITY = "终孔移交单"
    OPERATION_TERM = "发起移交"
    ACTION_HOLD = None
    RELATED_MODULES = [
        "groundwater_obs", "stable_water_receipt", "collar_datum", "borehole_record",
    ]
    LIST_FIELDS = [
        "移交单号", "所属项目", "钻孔编号", "水文回执编号",
        "孔口标高基准编号", "稳定水面标高", "移交材料", "待补核测量", "备注说明",
    ]
    REQUIRED_FIELDS = ["钻孔编号"]
    STATUS_ORDER = ["待核对", "已移交", "待补核", "已关闭"]
    ACTION_RULES = {
        "执行移交": "已移交",
        "标记待补核": "待补核",
        "补核完成": "已关闭",
    }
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
        if action == "补核完成":
            pending = entry.get("待补核测量")
            if pending and not values.get("复测回执编号") and not values.get("补核测量编号"):
                return None, (
                    "仍有待补核测量，需提供新的复测回执编号或补核测量编号后才能关闭"
                ), None
            entry["status"] = "已关闭"
            entry["pending"] = False
            entry["关闭时间"] = now_text()
            if values.get("补核测量编号"):
                entry["补核测量编号"] = values["补核测量编号"]
            if values.get("复测回执编号"):
                entry["复测回执编号"] = values["复测回执编号"]
            if remark:
                entry["备注说明"] = remark
            return entry, f"{self.ENTITY}已补核关闭", None

        project = project_of(entry)
        hole = hole_of(entry)
        try:
            context = build_handover_context(
                project=project,
                hole=hole,
                boreholes=store.rows("borehole_record"),
                observations=store.rows("groundwater_obs"),
                receipts=store.rows("stable_water_receipt"),
                datums=store.rows("collar_datum"),
                receipt_no=values.get("水文回执编号") or entry.get("水文回执编号"),
                datum_no=values.get("基准编号"),
            )
        except WaterLevelRuleError as error:
            return None, str(error), None

        stamp = now_text()
        transfer: dict[str, Any] = self._apply(entry, context, stamp, action)
        entry["所属项目"] = context.project
        if remark:
            entry["备注说明"] = remark
        if action == "执行移交":
            entry["status"] = "已移交"
            entry["pending"] = False
        elif action == "标记待补核":
            entry["status"] = "待补核"
            entry["pending"] = True
        transfer["记录"] = {
            "移交单号": entry.get("移交单号"),
            "所属项目": context.project,
            "钻孔编号": context.hole,
            "水文回执编号": context.receipt.get("回执编号"),
            "孔口标高基准编号": context.benchmark.datum_no,
            "孔口标高": context.benchmark.collar_elevation,
            "稳定水面标高": context.receipt.get("稳定水面标高"),
            "移交材料": context.materials,
            "待补核测量": context.pending_checks,
        }
        message = (
            f"移交单 {entry.get('移交单号')} 已核对回执 {context.receipt.get('回执编号')}："
            f"此次实测值关联基准 {context.benchmark.datum_no}（{context.benchmark.collar_elevation} 米），"
            f"稳定水面标高 {context.receipt.get('稳定水面标高')} 米；"
            f"移交材料：{context.material_text()}；"
            f"待补核测量：{context.pending_text()}"
        )
        return entry, message, transfer

    @staticmethod
    def _apply(
        entry: dict[str, Any], context: HandoverContext, stamp: str, action: str
    ) -> dict[str, Any]:
        entry["水文回执编号"] = context.receipt.get("回执编号")
        entry["观测记录编号"] = context.observation.get("id")
        entry["孔口标高基准编号"] = context.benchmark.datum_no
        entry["孔口标高"] = context.benchmark.collar_elevation
        entry["稳定水面标高"] = context.receipt.get("稳定水面标高")
        entry["稳定埋深"] = context.receipt.get("稳定埋深")
        entry["移交材料"] = context.material_text()
        entry["待补核测量"] = context.pending_text()
        entry["待补核测量明细"] = context.pending_checks
        entry["移交材料明细"] = context.materials
        entry["核对时间"] = stamp
        if context.new_benchmark is not None:
            entry["新测基准编号"] = context.new_benchmark.datum_no
            entry["新测孔口标高"] = context.new_benchmark.collar_elevation
        if action == "执行移交":
            entry["status"] = "已移交"
            entry["pending"] = False
        return {
            "所属项目": context.project,
            "钻孔编号": context.hole,
            "水文回执编号": context.receipt.get("回执编号"),
            "孔口标高基准编号": context.benchmark.datum_no,
            "孔口标高": context.benchmark.collar_elevation,
            "稳定水面标高": context.receipt.get("稳定水面标高"),
            "稳定埋深": context.receipt.get("稳定埋深"),
            "移交材料": context.materials,
            "待补核测量": context.pending_checks,
            "需补核": context.needs_check,
        }

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        new_id = next_id(rows)
        entry = {
            "id": new_id,
            "移交单号": str(values.get("移交单号") or "").strip() or f"HO-{new_id:04d}",
            "所属项目": values.get("所属项目"),
            "钻孔编号": values.get("钻孔编号"),
            "水文回执编号": values.get("水文回执编号"),
            "备注说明": values.get("备注说明") or "",
            "status": self.STATUS_ORDER[0],
            "pending": True,
            "abnormal": False,
        }
        try:
            context = build_handover_context(
                project=project_of(entry),
                hole=hole_of(entry),
                boreholes=store.rows("borehole_record"),
                observations=store.rows("groundwater_obs"),
                receipts=store.rows("stable_water_receipt"),
                datums=store.rows("collar_datum"),
                receipt_no=values.get("水文回执编号") or entry.get("水文回执编号"),
                datum_no=values.get("基准编号"),
            )
        except WaterLevelRuleError as error:
            return None, [str(error)]
        self._apply(entry, context, now_text(), "发起移交")
        entry["所属项目"] = context.project
        rows.append(entry)
        return entry, []
