"""稳定水面标高换算与孔口标高基准核验。

所有换算都遵循同一条规则：稳定水面标高 = 本项目同孔孔口标高 - 稳定埋深。

- 孔口标高必须来自本项目、本钻孔的基准记录或钻孔档案，不能用别的项目的同孔数据，
  也不能把缺失的基准当成 0 米。
- 读数必须先和本项目同孔的实际孔深核对，超出孔深的记录不能确认、不能出具回执。
- 回执出具时把当时采用的基准和读数一起固化成快照；基准后来调整时，旧回执仍按原编号
  保留原基准和原读数，新结果必须按新基准重新换算。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

CENT = Decimal("0.01")
CONFIRMED_STATUSES = {"已确认"}
PENDING_DATUM_STATUSES = {"待确认", "已补录"}
DEPTH_FIELDS = ("稳定埋深", "稳定水位", "实测埋深")
PROJECT_FIELDS = ("所属项目", "项目编号", "项目名称")
HOLE_FIELDS = ("钻孔编号", "孔号")
COLLAR_FIELDS = ("孔口标高", "基准高程", "标高")
MEASURED_AT_FIELDS = ("测量时间", "观测时间", "测量日期", "记录时间")


class WaterLevelRuleError(ValueError):
    """业务规则不允许继续换算或确认。"""


def text_key(value: Any) -> str:
    return str(value or "").strip().casefold()


def first_value(row: dict[str, Any], fields: Iterable[str]) -> Any:
    for field in fields:
        value = row.get(field)
        if value is not None and str(value).strip() != "":
            return value
    return None


def project_of(row: dict[str, Any]) -> str:
    value = first_value(row, PROJECT_FIELDS)
    return str(value).strip() if value is not None else ""


def hole_of(row: dict[str, Any]) -> str:
    value = first_value(row, HOLE_FIELDS)
    return str(value).strip() if value is not None else ""


def measured_at(row: dict[str, Any]) -> str:
    value = first_value(row, MEASURED_AT_FIELDS)
    return str(value).strip() if value is not None else ""


def same_hole(row: dict[str, Any], project: str, hole: str) -> bool:
    return (
        text_key(project_of(row)) == text_key(project)
        and text_key(hole_of(row)) == text_key(hole)
    )


def parse_decimal(value: Any, label: str) -> Decimal:
    text = str(value).strip() if value is not None else ""
    if not text:
        raise WaterLevelRuleError(f"缺少{label}")
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        raise WaterLevelRuleError(f"{label}「{text}」不是有效数值") from None
    if not number.is_finite():
        raise WaterLevelRuleError(f"{label}「{text}」不是有效数值")
    return number


def decimal_text(number: Decimal) -> str:
    """统一保留两位小数：-4.6 要显示为 -4.60。"""
    return format(number.quantize(CENT), "f")


def depth_value(observation: dict[str, Any]) -> Any:
    value = first_value(observation, DEPTH_FIELDS)
    if value is None:
        raise WaterLevelRuleError("缺少稳定埋深，无法换算稳定水面标高")
    return value


def datum_number(row: dict[str, Any]) -> str:
    value = str(row.get("基准编号") or "").strip()
    if value:
        return value
    return f"BM-{int(row.get('id', 0) or 0):04d}"


def receipt_number(row: dict[str, Any]) -> str:
    value = str(row.get("回执编号") or "").strip()
    if value:
        return value
    return f"SW-{int(row.get('id', 0) or 0):04d}"


def handover_number(row: dict[str, Any]) -> str:
    value = str(row.get("移交单号") or "").strip()
    if value:
        return value
    return f"HO-{int(row.get('id', 0) or 0):04d}"


def next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0) or 0) for row in rows), default=0) + 1


@dataclass(frozen=True)
class Benchmark:
    """一次换算所采用的孔口标高基准。"""

    datum_no: str
    collar_elevation: str
    measurement_time: str
    source: str
    confirmed: bool
    datum_id: int | None = None
    status: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "基准编号": self.datum_no,
            "孔口标高": self.collar_elevation,
            "测量时间": self.measurement_time,
            "基准来源": self.source,
            "是否已确认": self.confirmed,
            "基准状态": self.status,
            "基准记录编号": self.datum_id,
        }


def _benchmark_from_datum(row: dict[str, Any]) -> Benchmark:
    value = first_value(row, COLLAR_FIELDS)
    number = parse_decimal(value, f"基准 {datum_number(row)} 的孔口标高")
    return Benchmark(
        datum_no=datum_number(row),
        collar_elevation=decimal_text(number),
        measurement_time=measured_at(row),
        source=str(row.get("测量来源") or "孔口标高基准记录"),
        confirmed=str(row.get("status") or "") in CONFIRMED_STATUSES,
        datum_id=int(row.get("id", 0) or 0) or None,
        status=str(row.get("status") or ""),
    )


def datums_for(
    datums: list[dict[str, Any]], project: str, hole: str
) -> list[dict[str, Any]]:
    return [row for row in datums if same_hole(row, project, hole)]


def active_datum(
    datums: list[dict[str, Any]], project: str, hole: str
) -> dict[str, Any] | None:
    """本项目同孔当前已确认的基准；没有就返回 None，绝不用 0 代替。"""
    confirmed = [
        row
        for row in datums_for(datums, project, hole)
        if str(row.get("status") or "") in CONFIRMED_STATUSES
    ]
    if not confirmed:
        return None
    return max(
        confirmed,
        key=lambda row: (str(row.get("确认时间") or ""), str(row.get("测量时间") or ""), int(row.get("id", 0) or 0)),
    )


def latest_datum(
    datums: list[dict[str, Any]], project: str, hole: str
) -> dict[str, Any] | None:
    """最近一笔本项目同孔测量，仅用于展示或提示补核，不参与自动换算。"""
    candidates = datums_for(datums, project, hole)
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda row: (str(row.get("测量时间") or ""), int(row.get("id", 0) or 0)),
    )


def find_datum(datums: list[dict[str, Any]], number: str) -> dict[str, Any] | None:
    wanted = text_key(number)
    return next((row for row in datums if text_key(datum_number(row)) == wanted), None)


def borehole_for(
    boreholes: list[dict[str, Any]], project: str, hole: str
) -> dict[str, Any] | None:
    candidates = [row for row in boreholes if same_hole(row, project, hole)]
    if not candidates:
        return None
    return max(candidates, key=lambda row: int(row.get("id", 0) or 0))


def infer_project(
    hole: str,
    rows: list[dict[str, Any]],
    project: Any = None,
) -> str:
    """缺所属项目时，只在孔号唯一归属一个项目时才推断，否则要求明确项目。"""
    project_text = str(project or "").strip()
    if project_text:
        return project_text
    wanted = text_key(hole)
    projects = sorted(
        {
            project_of(row)
            for row in rows
            if text_key(hole_of(row)) == wanted and project_of(row)
        }
    )
    if len(projects) == 1:
        return projects[0]
    if not projects:
        raise WaterLevelRuleError(
            f"缺少所属项目，且没有钻孔 {hole} 的档案可供推断"
        )
    raise WaterLevelRuleError(
        f"孔号 {hole} 同时出现在项目 {'、'.join(projects)}，必须明确所属项目"
    )


def resolve_benchmark(
    *,
    project: str,
    hole: str,
    datums: list[dict[str, Any]],
    boreholes: list[dict[str, Any]],
    observation: dict[str, Any] | None = None,
    datum_no: Any = None,
    collar_elevation: Any = None,
) -> Benchmark:
    """按“指定基准 > 已确认基准 > 最新基准记录 > 记录中的孔口标高 > 钻孔档案”取基准。"""
    if datum_no is not None and str(datum_no).strip():
        row = find_datum(datums, str(datum_no).strip())
        if row is None:
            raise WaterLevelRuleError(f"孔口标高基准 {datum_no} 不存在")
        if not same_hole(row, project, hole):
            raise WaterLevelRuleError(
                f"孔口标高基准 {datum_number(row)} 不属于项目 {project} 的钻孔 {hole}"
            )
        return _benchmark_from_datum(row)

    if collar_elevation is not None and str(collar_elevation).strip():
        value = parse_decimal(collar_elevation, "孔口标高")
        return Benchmark(
            datum_no="",
            collar_elevation=decimal_text(value),
            measurement_time="",
            source="本次指定的孔口标高",
            confirmed=True,
        )

    active = active_datum(datums, project, hole)
    if active is not None:
        return _benchmark_from_datum(active)

    # 未确认的补录/待确认基准不自动采用，只能显式指定；否则退到钻孔档案里的孔口标高。
    if observation is not None:
        value = first_value(observation, COLLAR_FIELDS)
        if value is not None:
            number = parse_decimal(value, "孔口标高")
            return Benchmark(
                datum_no=str(observation.get("孔口标高基准编号") or "").strip(),
                collar_elevation=decimal_text(number),
                measurement_time=measured_at(observation),
                source="水文观测记录中的孔口标高",
                confirmed=False,
            )

    borehole = borehole_for(boreholes, project, hole)
    if borehole is not None:
        value = first_value(borehole, COLLAR_FIELDS)
        if value is not None:
            number = parse_decimal(value, "钻孔档案孔口标高")
            return Benchmark(
                datum_no="",
                collar_elevation=decimal_text(number),
                measurement_time=str(borehole.get("钻探日期") or ""),
                source="钻孔档案孔口标高",
                confirmed=False,
            )

    raise WaterLevelRuleError(
        f"缺少项目 {project} 钻孔 {hole} 的孔口标高基准，不能将无基准高程按 0 米换算"
    )


def borehole_depth_value(
    borehole: dict[str, Any] | None, observation: dict[str, Any]
) -> tuple[Decimal | None, str]:
    """返回（实际孔深, 原始文本）。没有登记孔深时返回 None，由调用方标注未核验。"""
    raw = first_value(borehole or {}, ("钻孔深度", "孔深", "终孔深度"))
    if raw is None:
        raw = first_value(observation, ("钻孔深度", "孔深", "终孔深度"))
    if raw is None or str(raw).strip() == "":
        return None, ""
    depth = parse_decimal(raw, "实际孔深")
    if depth <= 0:
        raise WaterLevelRuleError(f"实际孔深「{raw}」无效，无法核对稳定埋深读数")
    return depth, str(raw).strip()


@dataclass(frozen=True)
class Conversion:
    project: str
    hole: str
    depth_text: str
    depth: Decimal
    borehole: dict[str, Any] | None
    hole_depth_text: str
    benchmark: Benchmark
    stable_elevation: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "所属项目": self.project,
            "钻孔编号": self.hole,
            "稳定埋深": self.depth_text,
            "实际孔深": self.hole_depth_text,
            "孔深核验": "已核对",
            "孔口标高基准编号": self.benchmark.datum_no,
            "孔口标高": self.benchmark.collar_elevation,
            "稳定水面标高": self.stable_elevation,
            "基准": self.benchmark.as_dict(),
        }


def convert_observation(
    observation: dict[str, Any],
    *,
    datums: list[dict[str, Any]],
    boreholes: list[dict[str, Any]],
    datum_no: Any = None,
    collar_elevation: Any = None,
) -> Conversion:
    hole = hole_of(observation)
    if not hole:
        raise WaterLevelRuleError("缺少钻孔编号，无法换算稳定水面标高")
    project = infer_project(hole, boreholes, project_of(observation))

    raw_depth = depth_value(observation)
    depth = parse_decimal(raw_depth, "稳定埋深")
    if depth < 0:
        raise WaterLevelRuleError(f"稳定埋深「{raw_depth}」不能为负数")

    borehole = borehole_for(boreholes, project, hole)
    hole_depth, hole_depth_text = borehole_depth_value(borehole, observation)
    if hole_depth is None:
        raise WaterLevelRuleError(
            f"缺少钻孔 {hole} 的实际孔深，无法核对稳定埋深读数"
        )
    if depth > hole_depth:
        raise WaterLevelRuleError(
            f"稳定埋深 {raw_depth} 米超出钻孔 {hole} 实际孔深 {hole_depth_text} 米，不能作为确认值"
        )

    benchmark = resolve_benchmark(
        project=project,
        hole=hole,
        datums=datums,
        boreholes=boreholes,
        observation=observation,
        datum_no=datum_no,
        collar_elevation=collar_elevation,
    )
    elevation = parse_decimal(benchmark.collar_elevation, "孔口标高") - depth
    return Conversion(
        project=project,
        hole=hole,
        depth_text=str(raw_depth).strip(),
        depth=depth,
        borehole=borehole,
        hole_depth_text=hole_depth_text,
        benchmark=benchmark,
        stable_elevation=decimal_text(elevation),
    )


def find_receipt(receipts: list[dict[str, Any]], number: str) -> dict[str, Any] | None:
    wanted = text_key(number)
    return next(
        (row for row in receipts if text_key(receipt_number(row)) == wanted), None
    )


def confirmed_observations(
    observations: list[dict[str, Any]], project: str, hole: str
) -> list[dict[str, Any]]:
    return [
        row
        for row in observations
        if same_hole(row, project, hole)
        and str(row.get("status") or "") == "已确认"
        and str(row.get("回执编号") or "").strip()
    ]


@dataclass
class HandoverContext:
    project: str
    hole: str
    borehole: dict[str, Any]
    observation: dict[str, Any]
    receipt: dict[str, Any]
    benchmark: Benchmark
    materials: list[dict[str, Any]]
    pending_checks: list[dict[str, Any]]
    new_benchmark: Benchmark | None

    @property
    def needs_check(self) -> bool:
        return bool(self.pending_checks)

    def material_text(self) -> str:
        return "；".join(
            f"{item['材料']} {item['编号']}" + (
                f"（{item['孔口标高']} 米）" if item.get("孔口标高") else ""
            )
            for item in self.materials
        )

    def pending_text(self) -> str:
        if not self.pending_checks:
            return "无"
        return "；".join(item["说明"] for item in self.pending_checks)


def _expected_check(
    *,
    datum: dict[str, Any],
    observation: dict[str, Any],
    receipt: dict[str, Any],
    cited: Benchmark,
    reason: str,
) -> dict[str, Any]:
    number = datum_number(datum)
    collar_raw = first_value(datum, COLLAR_FIELDS)
    measured = measured_at(datum)
    source = str(datum.get("测量来源") or "孔口标高记录")
    depth_text = str(
        first_value(observation, DEPTH_FIELDS)
        or receipt.get("稳定埋深")
        or receipt.get("稳定水位")
        or ""
    ).strip()

    collar_text = str(collar_raw).strip() if collar_raw is not None else ""
    expected = ""
    try:
        collar = parse_decimal(collar_raw, "孔口标高")
        depth = parse_decimal(depth_text, "稳定埋深")
        expected = decimal_text(collar - depth)
    except WaterLevelRuleError:
        expected = ""

    detail = (
        f"{number} 孔口标高 {collar_text} 米"
        f"（测量时间 {measured or '未填'}，{source}）："
        f"{reason}；按该基准复测 {hole_of(observation)} 稳定埋深 {depth_text or '未填'} 米"
    )
    if expected:
        detail += f"应得稳定水面标高 {expected} 米"
    else:
        detail += "暂不能换算，需先补齐基准或埋深"

    return {
        "类型": "孔口标高基准补核",
        "基准编号": number,
        "孔口标高": collar_text,
        "测量时间": measured,
        "测量来源": source,
        "基准状态": str(datum.get("status") or ""),
        "原因": reason,
        "需补核测量": f"按 {number} 复测稳定埋深 {depth_text} 米并重新出具回执",
        "预计稳定水面标高": expected,
        "说明": detail,
    }


def build_handover_context(
    *,
    project: str,
    hole: str,
    boreholes: list[dict[str, Any]],
    observations: list[dict[str, Any]],
    receipts: list[dict[str, Any]],
    datums: list[dict[str, Any]],
    receipt_no: Any = None,
    datum_no: Any = None,
) -> HandoverContext:
    if not hole:
        raise WaterLevelRuleError("终孔移交需要明确钻孔编号")
    project = infer_project(hole, boreholes, project)

    borehole = borehole_for(boreholes, project, hole)
    if borehole is None:
        raise WaterLevelRuleError(f"缺少项目 {project} 钻孔 {hole} 的钻孔档案，不能办理终孔移交")

    receipt: dict[str, Any] | None = None
    observation: dict[str, Any] | None = None
    if receipt_no is not None and str(receipt_no).strip():
        receipt = find_receipt(receipts, str(receipt_no).strip())
        if receipt is None:
            raise WaterLevelRuleError(f"水文回执 {receipt_no} 不存在")
        if not same_hole(receipt, project, hole):
            raise WaterLevelRuleError(
                f"水文回执 {receipt_number(receipt)} 不属于项目 {project} 的钻孔 {hole}"
            )
        obs_id = int(receipt.get("观测记录编号") or 0)
        observation = next(
            (row for row in observations if int(row.get("id", 0) or 0) == obs_id), None
        )
        if observation is None:
            raise WaterLevelRuleError(
                f"水文回执 {receipt_number(receipt)} 没有对应的水文观测记录"
            )
    else:
        confirmed = confirmed_observations(observations, project, hole)
        for candidate in sorted(
            confirmed,
            key=lambda row: (str(row.get("观测时间") or row.get("观测日期") or ""), int(row.get("id", 0) or 0)),
            reverse=True,
        ):
            linked = find_receipt(receipts, str(candidate.get("回执编号") or ""))
            if linked is not None:
                observation = candidate
                receipt = linked
                break
        if receipt is None or observation is None:
            raise WaterLevelRuleError(
                f"项目 {project} 钻孔 {hole} 没有已确认的水文观测记录，不能办理终孔移交"
            )

    if str(observation.get("status") or "") != "已确认":
        raise WaterLevelRuleError(
            f"水文观测记录 {observation.get('id')} 尚未确认，不能作为终孔移交依据"
        )

    cited_number = str(receipt.get("孔口标高基准编号") or "").strip()
    cited_raw = receipt.get("孔口标高", first_value(receipt, COLLAR_FIELDS))
    if cited_raw is None or str(cited_raw).strip() == "":
        raise WaterLevelRuleError(
            f"水文回执 {receipt_number(receipt)} 缺少孔口标高基准，不能移交"
        )
    cited = Benchmark(
        datum_no=cited_number,
        collar_elevation=decimal_text(parse_decimal(cited_raw, "回执孔口标高")),
        measurement_time=str(receipt.get("基准测量时间") or ""),
        source="水文回执采用的孔口标高基准",
        confirmed=True,
    )

    materials = [
        {
            "材料": "钻孔档案",
            "编号": hole_of(borehole) or hole,
            "记录编号": int(borehole.get("id", 0) or 0),
            "状态": "已准备",
        },
        {
            "材料": "水文观测记录",
            "编号": f"#{int(observation.get('id', 0) or 0)}",
            "记录编号": int(observation.get("id", 0) or 0),
            "状态": "已确认",
        },
        {
            "材料": "水文回执",
            "编号": receipt_number(receipt),
            "记录编号": int(receipt.get("id", 0) or 0),
            "稳定水面标高": receipt.get("稳定水面标高"),
            "状态": "已准备",
        },
        {
            "材料": "孔口标高基准表",
            "编号": cited.datum_no,
            "孔口标高": cited.collar_elevation,
            "测量时间": cited.measurement_time,
            "状态": "已准备",
        },
    ]

    pending: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_pending(row: dict[str, Any], reason: str) -> None:
        number = datum_number(row)
        if number in seen:
            return
        seen.add(number)
        pending.append(
            _expected_check(
                datum=row,
                observation=observation,
                receipt=receipt,
                cited=cited,
                reason=reason,
            )
        )

    # 显式随移交收到的新测基准，即使还没确认，也先列为待补核测量。
    if datum_no is not None and str(datum_no).strip():
        row = find_datum(datums, str(datum_no).strip())
        if row is None:
            raise WaterLevelRuleError(f"孔口标高基准 {datum_no} 不存在")
        if not same_hole(row, project, hole):
            raise WaterLevelRuleError(
                f"孔口标高基准 {datum_number(row)} 不属于项目 {project} 的钻孔 {hole}"
            )
        if datum_number(row) != cited_number:
            add_pending(
                row,
                f"终孔移交收到新测基准 {datum_number(row)}，与回执采用的 {cited_number or '未编号基准'} 不一致",
            )

    # 本项目同孔里尚未纳入回执的补录/待确认测量，就是要补核的测量。
    for row in datums_for(datums, project, hole):
        if datum_number(row) == cited_number or datum_number(row) in seen:
            continue
        if str(row.get("status") or "") not in PENDING_DATUM_STATUSES:
            continue
        add_pending(
            row,
            f"该测量未纳入回执 {receipt_number(receipt)} 采用的基准 {cited_number or '未编号基准'}",
        )

    # 当前已启用基准和回执基准不一致时，也必须补核。
    active = active_datum(datums, project, hole)
    if (
        active is not None
        and datum_number(active) != cited_number
        and datum_number(active) not in seen
    ):
        add_pending(
            active,
            f"当前已确认基准 {datum_number(active)} 与回执采用的 {cited_number or '未编号基准'} 不一致",
        )

    new_benchmark: Benchmark | None = None
    if pending:
        row = find_datum(datums, pending[0]["基准编号"])
        if row is not None:
            new_benchmark = _benchmark_from_datum(row)

    return HandoverContext(
        project=project,
        hole=hole,
        borehole=borehole,
        observation=observation,
        receipt=receipt,
        benchmark=cited,
        materials=materials,
        pending_checks=pending,
        new_benchmark=new_benchmark,
    )
