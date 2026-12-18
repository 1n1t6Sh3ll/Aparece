"""TEAM-42 experiments. All metrics below are SYNTHETIC, TEST-ONLY numbers; no benchmark or model is run."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from experiments import __main__ as cli, lift  # noqa: E402

CATALOG = Path(__file__).parent / "fixtures" / "dashboard_records.jsonl"
client = TestClient(main.app)


def synthetic_report(values, k=3, language="en", per_language=True):
    """Test-only report in benchmark/metrics.py build_report shape. values: {model: {product_id: mention_rate}}.
    per_language=True includes languages[lang].products (as build_report does); per_language=False
    simulates an older report without them."""
    def summary(rows):
        out = {"responses": 10, "any_catalog_mention_rate": 0.5, "stability": None, "unmatched_mentions": 0, "sites": {}}
        return {**out, "products": rows} if rows is not None else out

    models = {}
    for m, prods in values.items():
        rows = {p: {"mention_rate": v, f"top{k}_rate": v / 2, "mrr": v / 3, "citation_rate": 0.0} for p, v in prods.items()}
        models[m] = {**summary(rows), "languages": {language: summary(rows if per_language else None)}}
    return {"k": k, "responses": 10, "models": models, "top_unmatched": []}


class ExperimentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "e.db")
        p = mock.patch.dict(os.environ, {"EXPERIMENTS_DB": self.db, "EXPERIMENTS_CATALOG": str(CATALOG)})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(client.headers.pop, "X-Manage-Token", None)

    def create(self, **kw):
        body = {"product_id": "p_target", "language": "en", "market": "US", "problem": "missing fabric weight",
                "intervention": "added GSM to description", "before_snapshot": "monitor:snapshot:1",
                "after_snapshot": "monitor:snapshot:2", "optimization_models": ["opt"], "holdout_models": ["hold"],
                "changed_products": ["p_heavy"], "accuracy_before": 0.9, **kw}
        r = client.post("/v1/experiments", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        client.headers["X-Manage-Token"] = r.json()["manage_token"]  # later calls act as this experiment's owner
        return r.json()["experiment"]

    def bench(self, eid, phase, split, t, c, hold_t=None, runs=(0.0, 0.01, -0.01)):
        """Post one synthetic report per run; treatment t, each control c (+ small per-run jitter)."""
        for i, j in enumerate(runs):
            vals = {"opt": {"p_target": t + j, "p_slim": c + j, "p_boxy": c, "p_linen": c - j},
                    "hold": {"p_target": (t if hold_t is None else hold_t) + j, "p_slim": c, "p_boxy": c, "p_linen": c}}
            r = client.post(f"/v1/experiments/{eid}/results",
                            json={"kind": "benchmark", "phase": phase, "split": split, "run": f"r{i}",
                                  "report": synthetic_report(vals)})
            self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def scenario(self, dev_post, hidden_post, hold_post=None, acc_after=0.92):
        eid = self.create()["id"]
        for split, post in (("dev", dev_post), ("hidden", hidden_post)):
            self.bench(eid, "baseline", split, 0.30, 0.20)
            self.bench(eid, "post", split, post, 0.25, hold_t=hold_post)
        r = client.post(f"/v1/experiments/{eid}/results", json={"kind": "accuracy", "phase": "after", "accuracy": acc_after})
        self.assertEqual(r.status_code, 201, r.text)
        return eid, r.json()["analysis"]

    def test_create_ids_and_auto_controls_exclude_changed(self):
        exp = self.create()
        self.assertEqual(exp["id"], "EXP-000001")
        self.assertEqual(exp["control_products"], ["p_slim", "p_boxy", "p_linen"])  # p_heavy changed -> excluded
        self.assertEqual(exp["control_source"], "auto: analysis/peers.py")
        self.assertEqual(self.create(control_products=["p_boxy"])["control_products"], ["p_boxy"])
        self.assertEqual(client.get("/v1/experiments/EXP-000002").json()["experiment"]["id"], "EXP-000002")

    def test_adjusted_lift_generalizes(self):
        _, a = self.scenario(dev_post=0.50, hidden_post=0.50)
        m = a["lifts"]["hidden"]["holdout"]["mention_rate"]
        self.assertEqual((m["raw_change_pp"], m["control_change_pp"], m["adjusted_lift_pp"]), (20.0, 5.0, 15.0))
        lo, hi = m["ci95_pp"]
        self.assertTrue(lo <= 15.0 <= hi and hi - lo < 5)
        self.assertEqual(a["status"], "reported")
        self.assertTrue(a["statement"].startswith("Observed adjusted visibility lift: +15.00 pp (95% bootstrap CI"))
        self.assertNotIn("caus", a["statement"].lower())
        self.assertFalse(a["dev_vs_hidden"]["overfitting_flag"])
        self.assertTrue(a["generalization"]["generalizes"])
        self.assertEqual(a["accuracy"], {"before": 0.9, "after": 0.92, "after_history": [0.92], "guardrail": "pass"})
        self.assertIsNotNone(a["lifts"]["dev"]["optimization"]["topk_rate"])

    def test_overfitting_flag(self):
        _, a = self.scenario(dev_post=0.50, hidden_post=0.35)  # hidden adjusted = 0 pp
        self.assertTrue(a["dev_vs_hidden"]["overfitting_flag"])
        self.assertEqual(a["status"], "flagged")

    def test_holdout_models_do_not_generalize(self):
        _, a = self.scenario(dev_post=0.50, hidden_post=0.50, hold_post=0.35)
        self.assertFalse(a["generalization"]["generalizes"])
        self.assertEqual(a["status"], "flagged")

    def test_accuracy_guardrail_rejects(self):
        _, a = self.scenario(dev_post=0.50, hidden_post=0.50, acc_after=0.85)
        self.assertEqual(a["accuracy"]["guardrail"], "fail")
        self.assertEqual(a["status"], "rejected")

    def test_results_append_only(self):
        self.scenario(dev_post=0.5, hidden_post=0.5)
        db = sqlite3.connect(self.db)
        for sql in ("UPDATE results SET kind = 'x'", "DELETE FROM results", "UPDATE experiments SET data = '{}'"):
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql)
        db.close()

    def test_export_dataset_jsonl(self):
        self.scenario(dev_post=0.5, hidden_post=0.5)
        out = os.path.join(self.tmp.name, "rows.jsonl")
        with mock.patch("builtins.print"):
            cli.main(["export", out])
        rows = [json.loads(line) for line in Path(out).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["id"], rows[0]["intervention"], rows[0]["adjusted_lift_pp"]),
                         ("EXP-000001", "added GSM to description", 15.0))
        self.assertEqual(rows[0]["before_snapshot"], "monitor:snapshot:1")

    def test_single_run_has_no_ci(self):
        eid = self.create()["id"]
        self.bench(eid, "baseline", "dev", 0.3, 0.2, runs=(0.0,))
        a = self.bench(eid, "post", "dev", 0.4, 0.2, runs=(0.0,))["analysis"]
        self.assertIsNone(a["lifts"]["dev"]["optimization"]["mention_rate"]["ci95_pp"])
        self.assertIn("no CI", a["statement"])

    def test_only_the_owner_can_read_or_add_results(self):
        eid = self.create()["id"]
        token = client.headers.pop("X-Manage-Token")
        url = f"/v1/experiments/{eid}"
        acc = {"kind": "accuracy", "phase": "after", "accuracy": 0.95}
        self.assertEqual(client.get(url).status_code, 401)
        self.assertEqual(client.post(url + "/results", json=acc).status_code, 401)
        self.assertEqual(client.get(url, headers={"X-Manage-Token": "wrong"}).status_code, 403)
        self.assertEqual(client.post(url + "/results", json=acc, headers={"X-Manage-Token": "wrong"}).status_code, 403)
        r = client.get(url, headers={"X-Manage-Token": token})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("owner_sha256", r.json()["experiment"])  # the hash never leaves the server
        self.assertEqual(client.post(url + "/results", json=acc, headers={"X-Manage-Token": token}).status_code, 201)

    def test_experiment_without_owner_hash_is_closed(self):
        from experiments import store
        eid = store.create({"product_id": "p", "language": "en"})["id"]  # made before ownership existed
        self.assertEqual(client.get(f"/v1/experiments/{eid}", headers={"X-Manage-Token": "x"}).status_code, 403)

    def test_errors(self):
        self.assertEqual(client.get("/v1/experiments/EXP-000999").status_code, 404)
        self.assertEqual(client.get("/v1/experiments/nope").status_code, 404)
        self.assertEqual(client.post("/v1/experiments", json={"product_id": "p"}).status_code, 422)
        bad = {"product_id": "p_target", "language": "en", "market": "US", "problem": "x", "intervention": "y",
               "optimization_models": ["a"], "holdout_models": ["a"]}
        self.assertEqual(client.post("/v1/experiments", json=bad).status_code, 422)
        eid = self.create()["id"]
        url = f"/v1/experiments/{eid}/results"
        self.assertEqual(client.post(url, json={"kind": "benchmark", "phase": "post"}).status_code, 422)
        other = synthetic_report({"opt": {"p_other": 0.5}})
        r = client.post(url, json={"kind": "benchmark", "phase": "post", "split": "dev", "report": other})
        self.assertEqual(r.status_code, 422)

    def test_language_rows_required(self):
        rep = synthetic_report({"opt": {"p_target": 0.1}})
        rep["models"]["opt"]["languages"]["de"] = {"products": {"p_target": {"mention_rate": 0.7, "top3_rate": 0.1, "mrr": 0.2}}}
        self.assertEqual(lift.extract_metrics(rep, {"p_target"}, "de")["opt"]["p_target"]["mention_rate"], 0.7)
        with self.assertRaises(lift.MissingLanguageMetrics):
            lift.extract_metrics(rep, {"p_target"}, "fr")  # never falls back to all-language rows

    def test_real_build_report_is_accepted(self):
        """Acceptance: a real benchmark/metrics.py build_report output (per-language product rows)
        is accepted by the experiments API; a report lacking those rows is still refused."""
        from benchmark.metrics import build_report
        products = [{"product_id": "p_target", "site": "shop.example.com", "url": "https://shop.example.com/p/p_target",
                     "aliases": ["Everyday Tee"], "name": "Everyday Tee", "brand": "Northwind"}]
        records = [{"provider": "mock", "model": "opt", "prompt_id": "q1", "variant": 0, "language": lang,
                    "split": "dev", "response_text": text}
                   for lang, text in (("en", "Try https://shop.example.com/p/p_target"), ("en", "nothing"),
                                      ("es", "nada"))]
        rep = json.loads(json.dumps(build_report(records, products)))  # as written to report.json
        self.assertEqual(rep["models"]["opt"]["languages"]["en"]["products"]["p_target"]["mention_rate"], 0.5)
        self.assertEqual(rep["models"]["opt"]["languages"]["es"]["products"]["p_target"]["mention_rate"], 0.0)
        eid = self.create()["id"]
        r = client.post(f"/v1/experiments/{eid}/results",
                        json={"kind": "benchmark", "phase": "baseline", "split": "dev", "report": rep})
        self.assertEqual(r.status_code, 201, r.text)
        rep["models"]["opt"]["languages"]["en"].pop("products")
        r = client.post(f"/v1/experiments/{eid}/results",
                        json={"kind": "benchmark", "phase": "baseline", "split": "dev", "report": rep})
        self.assertEqual(r.status_code, 422)
        self.assertIn("per-language product metrics", r.json()["detail"])
        r = client.post(f"/v1/experiments/{eid}/results", json={"kind": "benchmark", "phase": "baseline", "split": "dev",
                        "report": synthetic_report({"opt": {"p_target": 0.3}}, per_language=False)})
        self.assertEqual(r.status_code, 422)

    def test_no_controls_reports_raw_change_only(self):
        eid = self.create(control_products=[])["id"]
        self.bench(eid, "baseline", "dev", 0.30, 0.20)
        self.bench(eid, "post", "dev", 0.50, 0.25)
        client.post(f"/v1/experiments/{eid}/results", json={"kind": "accuracy", "phase": "after", "accuracy": 0.95})
        a = client.get(f"/v1/experiments/{eid}").json()["analysis"]
        m = a["lifts"]["dev"]["optimization"]["mention_rate"]
        self.assertEqual((m["raw_change_pp"], m["adjusted_lift_pp"], m["measure"]), (20.0, None, "raw"))
        self.assertIn("no control products — adjusted lift not available", a["statement"])
        self.assertNotIn("adjusted visibility lift", a["statement"])

    def test_accuracy_failure_is_sticky(self):
        eid, a = self.scenario(dev_post=0.50, hidden_post=0.50, acc_after=0.85)
        url = f"/v1/experiments/{eid}/results"
        a = client.post(url, json={"kind": "accuracy", "phase": "after", "accuracy": 0.99}).json()["analysis"]
        self.assertEqual((a["accuracy"]["guardrail"], a["status"]), ("fail", "rejected"))
        self.assertEqual(a["accuracy"]["after_history"], [0.85, 0.99])
        self.assertEqual(client.post(url, json={"kind": "accuracy", "phase": "before", "accuracy": 0.5}).status_code, 409)

    def test_unknown_accuracy_is_unverified(self):
        eid = self.create(accuracy_before=None)["id"]
        self.bench(eid, "baseline", "dev", 0.30, 0.20)
        a = self.bench(eid, "post", "dev", 0.50, 0.25)["analysis"]
        self.assertEqual((a["accuracy"]["guardrail"], a["status"]), ("unknown", "unverified"))
        self.assertTrue(a["statement"].startswith("Unverified (accuracy guardrail unknown): Observed adjusted"))


if __name__ == "__main__":
    unittest.main()
