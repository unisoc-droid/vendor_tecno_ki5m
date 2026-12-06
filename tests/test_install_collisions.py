"""Synthetic fixtures only: no tree scan, build tools, or donor binaries."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools/check_install_collisions.py"
SPEC = importlib.util.spec_from_file_location("check_install_collisions", SCRIPT)
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)


class InstallCollisionsTest(unittest.TestCase):
    def cli(self, copies, installs=None, *options):
        with tempfile.TemporaryDirectory(prefix="install-collisions-") as temporary:
            directory = Path(temporary)
            copy_path = directory / "copies.mk"
            if copies is not None:
                copy_path.write_text(copies, encoding="utf-8")
            command = [sys.executable, "-B", str(SCRIPT), "--copy-mk", str(copy_path)]
            if installs is not None:
                install_path = directory / "installs.mk"
                install_path.write_text(installs, encoding="utf-8")
                command.extend(["--soong-installs", str(install_path)])
            result = subprocess.run(command + list(options), cwd=directory,
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.stderr, "")
            return result.returncode, json.loads(result.stdout)

    def test_literals_comments_assignments_and_owner(self):
        text = (
            "# ignored:vendor/bin/hw/hostapd\n"
            "OTHER := ignored:vendor/bin/hw/hostapd \\\n"
            "    ignored:vendor/bin/hw/wpa_supplicant\n"
            "PRODUCT_COPY_FILES += \\\n"
            "    blobs/a:$(TARGET_COPY_OUT_VENDOR)/etc/a:tecno \\\n"
            "    blobs/b:vendor/etc/b # ignored:vendor/bin/vndservicemanager\n"
            "\nblobs/c:vendor/etc/c\n"
        )
        code, report = self.cli(text)
        self.assertEqual(code, 0)
        self.assertEqual(report["copy_count"], 3)
        self.assertEqual(report["copies"][0], {
            "source": "blobs/a", "destination": "vendor/etc/a", "owner": "tecno", "line": 5})
        self.assertFalse(report["graph_checked"])
        self.assertTrue(any("build success" in limit for limit in report["limits"]))

    def test_all_known_owners(self):
        text = "\n".join(f"blob/{index}:{path}"
                         for index, path in enumerate(CHECKER.SOURCE_OWNERS))
        code, report = self.cli(text)
        self.assertEqual(code, 1)
        conflicts = report["known_ownership_conflicts"]
        self.assertEqual(len(conflicts), 12)
        self.assertEqual({entry["module"] for entry in conflicts},
                         {"hostapd", "wpa_supplicant", "vndservicemanager",
                          "android.hardware.cas@1.2-service", "libclearkeycasplugin"})

    def test_distinct_sources_collide_but_identical_copies_do_not(self):
        code, report = self.cli("a:vendor/etc/a\na:vendor/etc/a\n")
        self.assertEqual(code, 0)
        self.assertEqual(report["copy_count"], 2)
        code, report = self.cli("a:vendor/etc/a\nb:vendor/etc/a\n")
        self.assertEqual(code, 1)
        self.assertEqual(report["duplicate_destination_conflicts"][0]["copy"]["line"], 2)

    def test_graph_finds_future_unknown_module_and_multiple_targets(self):
        code, report = self.cli(
            "a:vendor/bin/future-service\nb:vendor/etc/future.rc\n",
            "# fixture\n"
            "out/target/product/ki5m/vendor/bin/future-service "
            "out/target/product/ki5m/vendor/etc/future.rc: prerequisite\n")
        self.assertEqual(code, 1)
        self.assertTrue(report["graph_checked"])
        self.assertFalse(report["known_ownership_conflicts"])
        conflicts = report["generated_target_conflicts"]
        self.assertEqual([item["line"] for item in conflicts], [1, 2])
        self.assertEqual([item["soong_line"] for item in conflicts], [2, 2])

    def test_generated_recipes_prerequisites_and_assignments_are_ignored(self):
        code, report = self.cli(
            "a:vendor/bin/future-service\n",
            "VALUE := out/target/product/ki5m/vendor/bin/future-service: ignored\n"
            "out/target/product/ki5m/vendor/bin/future-service := ignored\n"
            "# out/target/product/ki5m/vendor/bin/future-service: ignored\n"
            "out/target/product/ki5m/vendor/etc/unrelated: "
            "out/target/product/ki5m/vendor/bin/future-service\n"
            "\techo out/target/product/ki5m/vendor/bin/future-service: ignored\n"
            "\t$(shell never-execute-this)\n")
        self.assertEqual(code, 0)
        self.assertTrue(report["graph_checked"])
        self.assertFalse(report["generated_target_conflicts"])

    def test_custom_product_out(self):
        for prefix in ("custom/ki5m", "/custom/ki5m"):
            with self.subTest(prefix=prefix):
                code, report = self.cli("a:vendor/etc/a", f"{prefix}/vendor/etc/a: input\n",
                                        "--product-out", prefix)
                self.assertEqual(code, 1)
                self.assertEqual(report["generated_target_conflicts"][0]["soong_line"], 1)

    def test_unresolved_variables_fail_with_literal_entries_retained(self):
        for token in ("$(SRC):vendor/etc/b", "b:$(OTHER)/etc/b",
                      "$(call copy-many, blobs)", "b:vendor/etc/b:$(OWNER)",
                      "$(call copy-many, $(BLOBS), vendor)",
                      "${call copy-many, ${BLOBS}, vendor}"):
            with self.subTest(token=token):
                code, report = self.cli("PRODUCT_COPY_FILES += a:vendor/etc/a " + token)
                self.assertEqual(code, 1)
                self.assertEqual(report["copy_count"], 1)
                self.assertEqual(report["unresolved_entries"][0]["entry"], token)

    def test_empty_or_unrecognizable_copy_input_is_error(self):
        for text in ("", "# empty\n", "PRODUCT_PACKAGES += hostapd\n",
                     "PRODUCT_COPY_FILES += $(UNKNOWN)\n", "a:system/etc/a\n"):
            with self.subTest(text=text):
                code, report = self.cli(text)
                self.assertEqual(code, 2)
                self.assertIn("No recognizable", report["errors"][0])
                if "$(UNKNOWN)" in text:
                    self.assertEqual(report["unresolved_entries"][0]["entry"], "$(UNKNOWN)")

    def test_malformed_copy_input_is_error(self):
        for token in ("a:", ":vendor/etc/a", "a:vendor/etc/a:owner:extra", "a:vendor//a",
                      "a:vendor/../a", "a:vendor/./a", "a:/vendor/etc/a", "a:vendor/etc/",
                      "a:vendor/etc/*", "not-a-copy"):
            with self.subTest(token=token):
                code, report = self.cli("PRODUCT_COPY_FILES += " + token)
                self.assertEqual(code, 2)
                self.assertIn("Copy line 1", report["errors"][0])

    def test_missing_files_and_bad_cli_are_errors(self):
        cases = ((None, ()), ("a:vendor/etc/a", ("--unknown",)),
                 ("a:vendor/etc/a", ("--soong-installs", "missing.mk")),
                 ("a:vendor/etc/a", ("--copy-mk",)))
        for copies, options in cases:
            with self.subTest(options=options, copies=copies):
                code, report = self.cli(copies, None, *options)
                self.assertEqual(code, 2)
                self.assertEqual(report["status"], "input_error")
                self.assertTrue(report["errors"])

    def test_empty_unrecognized_or_malformed_graph_is_error(self):
        for text in ("", "# empty", "other-target: out/target/product/ki5m/vendor/etc/a",
                     "out/target/product/other/vendor/etc/a: input",
                     "\techo out/target/product/ki5m/vendor/etc/a: ignored",
                     "out/target/product/ki5m/vendor/../etc/a: input"):
            with self.subTest(text=text):
                code, report = self.cli("a:vendor/etc/a", text)
                self.assertEqual(code, 2)
                self.assertFalse(report["graph_checked"])

    def test_invalid_product_out_and_encoding_are_errors(self):
        code, report = self.cli("a:vendor/etc/a", "out/vendor/etc/a: input",
                                "--product-out", "out/../target")
        self.assertEqual(code, 2)
        self.assertIn("--product-out", report["errors"][0])
        with tempfile.TemporaryDirectory(prefix="install-collisions-") as temporary:
            path = Path(temporary) / "invalid.mk"
            path.write_bytes(b"\xff")
            with self.assertRaises(CHECKER.InputError):
                CHECKER.read_text(path)


if __name__ == "__main__":
    unittest.main()
