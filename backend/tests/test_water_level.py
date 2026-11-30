"""稳定水面标高换算、回执留痕和终孔移交的回归测试。

运行：cd backend && .venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

DB_PATH = os.path.join(tempfile.mkdtemp(prefix="workbench-test-"), "workbench.sqlite3")
os.environ["WORKBENCH_DB"] = DB_PATH

from app.domain.water_level import WaterLevelRuleError, convert_observation  # noqa: E402
from app.services import service_for  # noqa: E402


class WaterLevelTestCase(unittest.TestCase):
    def setUp(self):
        for path in (DB_PATH, DB_PATH + "-journal"):
            if os.path.exists(path):
                os.remove(path)
        import app.store as store_module
        import app.services as services_module

        importlib.reload(store_module)
        importlib.reload(services_module)
        self.gw = services_module.service_for("groundwater_obs")
        self.receipts = services_module.service_for("stable_water_receipt")
        self.datums = services_module.service_for("collar_datum")
        self.handover = services_module.service_for("borehole_handover")

    def rows(self, service):
        return service.list_entries(size=1000)[0]

    def observation(self, obs_id):
        return self.gw.get_entry(obs_id)

    # ---- 换算规则 ----

    def test_convert_uses_this_projects_collar_elevation(self):
        conversion = convert_observation(
            self.observation(4),
            datums=self.rows(self.datums),
            boreholes=service_for("borehole_record").list_entries(size=1000)[0],
        )
        self.assertEqual(conversion.stable_elevation, "-4.75")
        self.assertEqual(conversion.benchmark.datum_no, "BM-0001")
        self.assertEqual(conversion.benchmark.collar_elevation, "-1.50")

    def test_same_hole_other_project_uses_its_own_datum(self):
        conversion = convert_observation(
            self.observation(5),
            datums=self.rows(self.datums),
            boreholes=service_for("borehole_record").list_entries(size=1000)[0],
        )
        self.assertEqual(conversion.benchmark.datum_no, "BM-0002")
        self.assertEqual(conversion.stable_elevation, "-12.25")

    def test_missing_benchmark_is_not_zero(self):
        entry, message, _ = self.gw.run_action(6, "复测水位", {}, None)
        self.assertIsNone(entry)
        self.assertIn("不能将无基准高程按 0 米换算", message)
        self.assertFalse(self.gw.get_entry(6)["回执编号"])

    def test_depth_beyond_borehole_is_rejected(self):
        entry, message, _ = self.gw.run_action(7, "复测水位", {}, None)
        self.assertIsNone(entry)
        self.assertIn("超出钻孔 H-31 实际孔深", message)
        self.assertEqual(self.gw.get_entry(7)["status"], "已观测")

    def test_ambiguous_hole_requires_project(self):
        created, missing = self.gw.create_entry(
            {"钻孔编号": "H-21", "初见水位": "3.0", "稳定水位": "3.25", "稳定埋深": "3.25"}
        )
        self.assertEqual(missing, [])
        entry, message, _ = self.gw.run_action(created["id"], "复测水位", {}, None)
        self.assertIsNone(entry)
        self.assertIn("必须明确所属项目", message)

    # ---- 回执与基准变更 ----

    def test_receipt_snapshot_and_new_benchmark_recalculation(self):
        entry, message, data = self.gw.run_action(4, "复测水位", {}, "首测")
        self.assertIn("-4.75", message)
        old_no = data["回执"]["回执编号"]

        self.datums.run_action(3, "确认基准", {}, None)
        entry, message, data = self.gw.run_action(4, "复测水位", {}, "改用 -1.35")
        self.assertIn("-4.60", message)

        old = self.receipts.get_by_number(old_no)
        self.assertEqual(old["孔口标高基准编号"], "BM-0001")
        self.assertEqual(old["孔口标高"], "-1.50")
        self.assertEqual(old["稳定埋深"], "3.25")
        self.assertEqual(old["稳定水面标高"], "-4.75")

        latest = self.receipts.get_by_number(data["回执"]["回执编号"])
        self.assertEqual(latest["孔口标高基准编号"], "BM-0003")
        self.assertEqual(latest["稳定水面标高"], "-4.60")

    def test_receipt_survives_restart_by_number(self):
        _, _, data = self.gw.run_action(4, "复测水位", {}, None)
        number = data["回执"]["回执编号"]

        import app.store as store_module
        import app.services as services_module

        importlib.reload(store_module)
        importlib.reload(services_module)
        receipts = services_module.service_for("stable_water_receipt")
        found = receipts.get_by_number(number)
        self.assertIsNotNone(found)
        self.assertEqual(found["稳定水面标高"], "-4.75")
        self.assertEqual(found["孔口标高基准编号"], "BM-0001")

    # ---- 终孔移交 ----

    def test_handover_reports_benchmark_materials_and_pending_check(self):
        self.gw.run_action(4, "复测水位", {}, None)
        created, missing = self.handover.create_entry(
            {"所属项目": "PROJ-0001", "钻孔编号": "H-21"}
        )
        self.assertEqual(missing, [])
        self.assertEqual(created["水文回执编号"], "SW-0002")
        self.assertEqual(created["孔口标高基准编号"], "BM-0001")
        self.assertEqual(created["稳定水面标高"], "-4.75")
        self.assertIn("SW-0002", created["移交材料"])
        self.assertIn("BM-0001", created["移交材料"])
        self.assertEqual(created["新测基准编号"], "BM-0003")
        self.assertIn("BM-0003", created["待补核测量"])
        self.assertIn("-4.60", created["待补核测量"])

    def test_handover_keeps_old_readings_with_old_benchmark(self):
        self.gw.run_action(4, "复测水位", {}, None)
        created, _ = self.handover.create_entry(
            {"所属项目": "PROJ-0001", "钻孔编号": "H-21"}
        )
        _, message, _ = self.handover.run_action(created["id"], "执行移交", {}, None)
        self.assertIn("-4.75", message)
        self.assertIn("BM-0001", message)
        self.assertEqual(created["稳定水面标高"], "-4.75")

    def test_handover_cannot_borrow_other_projects_benchmark(self):
        self.gw.run_action(5, "复测水位", {}, None)  # PROJ-0002 的 H-21 回执 SW-0002
        created, missing = self.handover.create_entry(
            {"所属项目": "PROJ-0001", "钻孔编号": "H-20"}
        )
        self.assertEqual(missing, [])
        entry, message, _ = self.handover.run_action(
            created["id"], "执行移交", {"基准编号": "BM-0002"}, None
        )
        self.assertIsNone(entry)
        self.assertIn("不属于项目 PROJ-0001", message)


if __name__ == "__main__":
    unittest.main()
