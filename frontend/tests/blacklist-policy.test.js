import test from "node:test";
import assert from "node:assert/strict";
import { blacklistFormError, isActiveBlacklistRule, serializeBlacklistForm } from "../src/utils/blacklistPolicy.js";

test("program rules retain explicit matching names and legacy rule types", () => {
  const form = { app_name: "Star Rail", description: "", match_type: "process_name", match_value: "StarRail.exe" };
  assert.equal(blacklistFormError(form), null);
  assert.equal(blacklistFormError({ ...form, app_name: " " }), "admin.appNameRequired");
  assert.equal(serializeBlacklistForm(form).match_value, "StarRail.exe");
  assert.equal(serializeBlacklistForm({ ...form, match_value: "" }).match_value, "Star Rail");
  assert.equal(serializeBlacklistForm({ ...form, match_type: "exe_path", match_value: "C:\\Games\\StarRail.exe" }).match_type, "exe_path");
});

test("legacy and invalid executable rules cannot appear as enforced", () => {
  const form = { app_name: "App", description: "", match_type: "window_title", match_value: "App" };
  assert.equal(blacklistFormError(form), "admin.inactiveTitleRule");
  assert.equal(isActiveBlacklistRule({ ...form, enabled: true }), false);
  assert.equal(isActiveBlacklistRule({ ...form, match_type: "process_name", enabled: false }), false);
  assert.equal(isActiveBlacklistRule({ ...form, match_type: "exe_path", enforceable: false }), false);
  assert.equal(blacklistFormError({ ...form, match_type: "exe_path", match_value: "App.exe" }), "admin.invalidExecutablePath");
  assert.equal(blacklistFormError({ ...form, match_type: "exe_path", match_value: "C:\\Apps\\App.exe" }), null);
  assert.equal(blacklistFormError({ ...form, match_type: "process_name", match_value: ".exe" }), "admin.invalidExecutableName");
});
