export function blacklistFormError(form) {
  if (!form.app_name.trim()) return "admin.appNameRequired";
  if (form.match_type === "window_title") return "admin.inactiveTitleRule";
  const value = form.match_value.trim() || form.app_name.trim();
  if (form.match_type === "exe_path") {
    const path = value.replace(/^"+|"+$/g, "");
    if (!/^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+[\\/]).+\.exe$/i.test(path)) {
      return "admin.invalidExecutablePath";
    }
  } else {
    const basename = value.split(/[\\/]/).at(-1).replace(/\.exe$/i, "");
    if (!/[\p{L}\p{N}]/u.test(basename)) return "admin.invalidExecutableName";
  }
  return null;
}

export function isActiveBlacklistRule(rule) {
  return rule.enabled !== false && rule.enforceable !== false && rule.match_type !== "window_title";
}

export function serializeBlacklistForm(form) {
  return {
    ...form,
    app_name: form.app_name.trim(),
    description: form.description.trim(),
    match_value: form.match_value.trim() || form.app_name.trim(),
  };
}
