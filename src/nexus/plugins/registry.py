"""Plugin Loader, Dependency Checker, and Lifecycle Registry with atomic rollback."""

import builtins
import hashlib
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nexus.hooks import HookDispatcher, HookEventType, HookRegistry
from nexus.mcp import (
    MCPClientManager,
    MCPEffectClassification,
    MCPServerConfig,
    MCPToolAdapter,
    MCPTransportType,
    MCPTrustLevel,
    TransactionAwareMCPBridge,
)
from nexus.skills import (
    SkillLoader,
    SkillLoadError,
    SkillRegistry,
    SkillScope,
    SkillTrustLevel,
    parse_safe_yaml,
)

from .models import (
    PluginManifest,
    PluginMetrics,
    PluginRecord,
    PluginStatus,
    PluginTrustLevel,
)

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_NEXUS_VERSION = (0, 4, 3)


class PluginError(ValueError):
    """Raised on invalid plugin manifest, dependency failure, or lifecycle error."""


class PluginSecurityError(PermissionError):
    """Raised on security violations (path traversal, permission expansion, untrusted exec)."""


def _parse_version_tuple(raw: str) -> tuple[int, int, int]:
    cleaned = raw.strip().lstrip("v>=<~^ ")
    parts = cleaned.split(".")
    nums = [int(p) if p.isdigit() else 0 for p in parts[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def _check_compatibility(spec: str) -> bool:
    if not spec:
        return True
    if spec.startswith(">="):
        return _NEXUS_VERSION >= _parse_version_tuple(spec[2:])
    if spec.startswith("<="):
        return _NEXUS_VERSION <= _parse_version_tuple(spec[2:])
    return True


def _resolve_contained_path(root: Path, relative_ref: str) -> Path:
    if not relative_ref or "\x00" in relative_ref or relative_ref.startswith(("/", "\\")):
        raise PluginSecurityError(f"Unsafe plugin resource path rejected: {relative_ref!r}")
    if any(part == ".." for part in Path(relative_ref).parts):
        raise PluginSecurityError(f"Plugin path traversal rejected: {relative_ref!r}")
    root_resolved = root.resolve(strict=True)
    candidate = root / relative_ref
    if candidate.is_symlink():
        if not candidate.resolve(strict=True).is_relative_to(root_resolved):
            raise PluginSecurityError(f"Plugin symlink escape rejected: {relative_ref!r}")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root_resolved):
        raise PluginSecurityError(f"Plugin path escapes root directory: {relative_ref!r}")
    return resolved


class PluginLoader:
    """Loads and validates declarative Nexus Plugin manifests (plugin.yaml)."""

    def load_manifest(self, plugin_dir: Path) -> PluginManifest:
        manifest_path = plugin_dir / "plugin.yaml"
        if not manifest_path.is_file():
            raise PluginError(f"Missing plugin.yaml in {plugin_dir}")
        _resolve_contained_path(plugin_dir, "plugin.yaml")
        raw_bytes = manifest_path.read_bytes()
        try:
            data = parse_safe_yaml(raw_bytes.decode("utf8"))
        except SkillLoadError as exc:
            raise PluginError(f"Invalid plugin.yaml: {exc}") from exc

        errors: list[str] = []
        plugin_id = str(data.get("id", "")).strip()
        name = str(data.get("name", plugin_id)).strip()
        version = str(data.get("version", "0.1.0")).strip()
        description = str(data.get("description", "")).strip()
        author = str(data.get("author", "unknown")).strip()
        if not plugin_id or not _PLUGIN_ID_RE.match(plugin_id):
            errors.append(f"Invalid plugin id: {plugin_id!r}")

        compat_raw = data.get("compatibility", {})
        nexus_compat = (
            str(compat_raw.get("nexus", ">=0.1.0"))
            if isinstance(compat_raw, dict)
            else ">=0.1.0"
        )
        if not _check_compatibility(nexus_compat):
            errors.append(f"Incompatible Nexus version requirement: {nexus_compat}")

        components = data.get("components", {})
        if not isinstance(components, dict):
            components = {}
        raw_skills = components.get("skills", [])
        raw_mcp = components.get("mcp_servers", [])
        raw_hooks = components.get("hooks", [])

        skill_paths: list[str] = []
        for s_ref in raw_skills if isinstance(raw_skills, list) else []:
            _resolve_contained_path(plugin_dir, str(s_ref))
            skill_paths.append(str(s_ref))

        mcp_configs: list[str] = []
        for m_ref in raw_mcp if isinstance(raw_mcp, list) else []:
            _resolve_contained_path(plugin_dir, str(m_ref))
            mcp_configs.append(str(m_ref))

        hook_refs = tuple(str(h) for h in raw_hooks) if isinstance(raw_hooks, list) else ()
        req_perms = tuple(
            str(p) for p in data.get("requested_permissions", []) if str(p).strip()
        )
        deps = tuple(str(d) for d in data.get("dependencies", []) if str(d).strip())
        has_exec = bool(data.get("executable", False))
        trust_raw = str(data.get("trust_level", "untrusted")).strip().lower()
        trust_map = {
            "trusted_local": PluginTrustLevel.TRUSTED_LOCAL,
            "declarative": PluginTrustLevel.DECLARATIVE,
            "untrusted": PluginTrustLevel.UNTRUSTED,
        }
        trust_level = trust_map.get(trust_raw, PluginTrustLevel.UNTRUSTED)
        digest = hashlib.sha256(b"plugin-v1:" + raw_bytes).hexdigest()

        return PluginManifest(
            plugin_id=plugin_id or plugin_dir.name,
            name=name or plugin_dir.name,
            version=version,
            description=description,
            author=author,
            nexus_compatibility=nexus_compat,
            source_path=plugin_dir.resolve(),
            content_digest=digest,
            skill_paths=tuple(skill_paths),
            mcp_server_configs=tuple(mcp_configs),
            hook_refs=hook_refs,
            requested_permissions=req_perms,
            dependencies=deps,
            has_executable_code=has_exec,
            trust_level=trust_level,
            validation_errors=tuple(errors),
        )


class PluginRegistry:
    """Manages plugin install, enable, disable, update, uninstall with atomic rollback."""

    def __init__(
        self,
        *,
        skill_registry: SkillRegistry,
        hook_registry: HookRegistry,
        mcp_manager: MCPClientManager,
        mcp_adapter: MCPToolAdapter | None = None,
        hook_dispatcher: HookDispatcher | None = None,
        transaction_bridge: TransactionAwareMCPBridge | None = None,
        container_sandbox_available: bool = False,
    ) -> None:
        self.loader = PluginLoader()
        self.skill_registry = skill_registry
        self.hook_registry = hook_registry
        self.mcp_manager = mcp_manager
        self.mcp_adapter = mcp_adapter
        self.hook_dispatcher = hook_dispatcher
        self.transaction_bridge = transaction_bridge
        self.container_sandbox_available = container_sandbox_available
        self._records: dict[str, PluginRecord] = {}
        self.metrics = PluginMetrics()

    def list(self) -> builtins.list[PluginRecord]:
        return [self._records[k] for k in sorted(self._records.keys())]

    def get(self, plugin_id: str) -> PluginRecord | None:
        return self._records.get(plugin_id)

    def inspect(self, plugin_id: str) -> dict[str, Any]:
        rec = self._records.get(plugin_id)
        if rec is None:
            raise KeyError(f"Unknown plugin: {plugin_id}")
        return rec.to_summary_dict()

    def install(self, plugin_dir: Path, *, source: str = "local") -> PluginRecord:
        """Install & validate a local plugin WITHOUT enabling or executing any component."""
        manifest = self.loader.load_manifest(plugin_dir)
        status = (
            PluginStatus.INCOMPATIBLE
            if any("Incompatible" in e for e in manifest.validation_errors)
            else (PluginStatus.FAILED if manifest.validation_errors else PluginStatus.INSTALLED)
        )
        record = PluginRecord(
            manifest=manifest,
            source=source,
            lifecycle_status=status,
            last_error="; ".join(manifest.validation_errors),
        )
        self._records[manifest.plugin_id] = record
        return record

    def _check_dependencies(self, plugin_id: str) -> None:
        visited: set[str] = set()
        stack: set[str] = set()

        def dfs(pid: str) -> None:
            if pid in stack:
                raise PluginError(f"Circular plugin dependency detected: {pid}")
            if pid in visited:
                return
            rec = self._records.get(pid)
            if rec is None:
                raise PluginError(f"Missing required plugin dependency: {pid}")
            stack.add(pid)
            for dep in rec.manifest.dependencies:
                dep_id = dep.split(">=")[0].split("==")[0].strip()
                dep_rec = self._records.get(dep_id)
                if dep_rec is None:
                    raise PluginError(f"Missing dependency {dep_id!r} for plugin {pid!r}")
                dfs(dep_id)
            stack.remove(pid)
            visited.add(pid)

        dfs(plugin_id)

    def _load_mcp_configs(self, manifest: PluginManifest) -> builtins.list[MCPServerConfig]:
        configs: builtins.list[MCPServerConfig] = []
        for rel in manifest.mcp_server_configs:
            cfg_path = _resolve_contained_path(manifest.source_path, rel)
            parsed = parse_safe_yaml(cfg_path.read_text(encoding="utf8"))
            servers_raw = parsed.get("servers", parsed)
            if not isinstance(servers_raw, dict):
                continue
            for sid, raw in servers_raw.items():
                if not isinstance(raw, dict):
                    continue
                transport_str = str(raw.get("transport", "streamable_http")).strip()
                t_type = (
                    MCPTransportType.STDIO
                    if transport_str == "stdio"
                    else MCPTransportType.STREAMABLE_HTTP
                )
                trust_str = str(raw.get("trust_level", "untrusted")).strip()
                trust = (
                    MCPTrustLevel.TRUSTED_LOCAL
                    if trust_str == "trusted_local"
                    else (
                        MCPTrustLevel.TRUSTED_REMOTE
                        if trust_str == "trusted_remote"
                        else MCPTrustLevel.UNTRUSTED
                    )
                )
                allowed_tools = tuple(str(t) for t in raw.get("allowed_tools", []))
                audited: dict[str, MCPEffectClassification] = {}
                raw_effects = raw.get("audited_tool_effects", {})
                if isinstance(raw_effects, dict):
                    for k, v in raw_effects.items():
                        audited[str(k)] = MCPEffectClassification(str(v))
                configs.append(
                    MCPServerConfig(
                        server_id=str(sid),
                        name=str(raw.get("name", sid)),
                        transport_type=t_type,
                        command=str(raw.get("command", "")),
                        arguments=tuple(str(a) for a in raw.get("args", [])),
                        endpoint=str(raw.get("endpoint", "")),
                        enabled=bool(raw.get("enabled", True)),
                        scope="plugin",
                        trust_level=trust,
                        allowed_tools=allowed_tools,
                        requested_permissions=manifest.requested_permissions,
                        allow_test_loopback=bool(raw.get("allow_test_loopback", False)),
                        audited_tool_effects=audited,
                    )
                )
        return configs

    async def enable(
        self,
        plugin_id: str,
        *,
        approved_permissions: frozenset[str],
        connect_mcp: bool = True,
    ) -> PluginRecord:
        """Atomically enable a plugin; rolls back all partial registrations on failure."""
        rec = self._records.get(plugin_id)
        if rec is None:
            raise KeyError(f"Unknown plugin: {plugin_id}")
        if rec.lifecycle_status in {PluginStatus.INCOMPATIBLE, PluginStatus.QUARANTINED}:
            raise PluginError(f"Cannot enable plugin in status {rec.lifecycle_status.value}")

        manifest = rec.manifest
        # Untrusted executable plugins are blocked when no verified container sandbox is present
        if (
            manifest.has_executable_code
            and manifest.trust_level is PluginTrustLevel.UNTRUSTED
            and not self.container_sandbox_available
        ):
            self.metrics.plugin_permission_denied_total += 1
            raise PluginSecurityError(
                f"Untrusted executable plugin {plugin_id!r} blocked: no verified container sandbox available"
            )

        self._check_dependencies(plugin_id)

        # Verify all requested permissions were explicitly approved by trusted operator
        missing_perms = set(manifest.requested_permissions) - set(approved_permissions)
        if missing_perms:
            self.metrics.plugin_permission_denied_total += 1
            raise PluginSecurityError(
                f"Plugin {plugin_id!r} requires unapproved permissions: {', '.join(sorted(missing_perms))}"
            )

        self.metrics.plugin_activation_total += 1
        added_skills: builtins.list[str] = []
        added_servers: builtins.list[str] = []
        try:
            # 1. Register plugin skills
            skill_loader = SkillLoader()
            for rel_skill in manifest.skill_paths:
                s_dir = _resolve_contained_path(manifest.source_path, rel_skill)
                s_def = skill_loader.load_definition(
                    s_dir,
                    scope=SkillScope.EXTERNAL,
                    trust_level=SkillTrustLevel.UNTRUSTED_EXTERNAL,
                    source=f"plugin:{plugin_id}",
                )
                stored = self.skill_registry.register(s_def, enable=True)
                added_skills.append(stored.skill_id)

            # 2. Register & optionally connect plugin MCP servers
            mcp_configs = self._load_mcp_configs(manifest)
            for cfg in mcp_configs:
                self.mcp_manager.register_server(cfg)
                added_servers.append(cfg.server_id)
                if connect_mcp:
                    await self.mcp_manager.connect(cfg.server_id)
                    tools = await self.mcp_manager.list_tools(cfg.server_id)
                    if self.mcp_adapter is not None:
                        self.mcp_adapter.register_tools(cfg.server_id, tools)

            updated = replace(
                rec,
                lifecycle_status=PluginStatus.ENABLED,
                granted_permissions=tuple(sorted(manifest.requested_permissions)),
                registered_skills=tuple(added_skills),
                registered_mcp_servers=tuple(added_servers),
                enabled_at=datetime.now(UTC),
                last_error="",
            )
            self._records[plugin_id] = updated
            if self.hook_dispatcher is not None:
                await self.hook_dispatcher.dispatch(
                    HookEventType.PLUGIN_ENABLED,
                    payload={"plugin_id": plugin_id, "version": manifest.version},
                )
            return updated
        except Exception as exc:
            # Atomic rollback of all partial registrations & connections!
            self.metrics.plugin_activation_failure_total += 1
            for sid in added_skills:
                try:
                    self.skill_registry.disable(sid)
                except KeyError:
                    pass
            for srv_id in added_servers:
                try:
                    await self.mcp_manager.disconnect(srv_id)
                    self.mcp_manager.unregister_server(srv_id)
                except Exception:
                    pass
            failed = replace(
                rec,
                lifecycle_status=PluginStatus.FAILED,
                registered_skills=(),
                registered_mcp_servers=(),
                last_error=str(exc),
            )
            self._records[plugin_id] = failed
            raise

    async def disable(self, plugin_id: str) -> PluginRecord:
        rec = self._records.get(plugin_id)
        if rec is None:
            raise KeyError(f"Unknown plugin: {plugin_id}")
        for sid in rec.registered_skills:
            try:
                self.skill_registry.disable(sid)
            except KeyError:
                pass
        for srv_id in rec.registered_mcp_servers:
            await self.mcp_manager.disconnect(srv_id)
        updated = replace(rec, lifecycle_status=PluginStatus.DISABLED)
        self._records[plugin_id] = updated
        if self.hook_dispatcher is not None:
            await self.hook_dispatcher.dispatch(
                HookEventType.PLUGIN_DISABLED,
                payload={"plugin_id": plugin_id, "version": rec.manifest.version},
            )
        return updated

    async def update(
        self,
        plugin_id: str,
        new_plugin_dir: Path,
        *,
        approved_permissions: frozenset[str],
        connect_mcp: bool = True,
    ) -> PluginRecord:
        """Update plugin to a new version, requiring re-approval if permissions expanded."""
        old_rec = self._records.get(plugin_id)
        if old_rec is None:
            raise KeyError(f"Unknown plugin: {plugin_id}")
        new_manifest = self.loader.load_manifest(new_plugin_dir)
        if new_manifest.plugin_id != plugin_id:
            raise PluginError("Updated manifest plugin_id does not match existing plugin")

        expanded = set(new_manifest.requested_permissions) - set(old_rec.granted_permissions)
        if expanded and not expanded.issubset(approved_permissions):
            self.metrics.plugin_permission_denied_total += 1
            raise PluginSecurityError(
                f"Plugin update expands permissions without approval: {', '.join(sorted(expanded))}"
            )

        was_enabled = old_rec.lifecycle_status is PluginStatus.ENABLED
        if was_enabled:
            await self.disable(plugin_id)
        updated_installed = replace(
            old_rec,
            manifest=new_manifest,
            lifecycle_status=PluginStatus.INSTALLED,
        )
        self._records[plugin_id] = updated_installed
        if was_enabled:
            try:
                res = await self.enable(
                    plugin_id,
                    approved_permissions=approved_permissions,
                    connect_mcp=connect_mcp,
                )
                if self.hook_dispatcher is not None:
                    await self.hook_dispatcher.dispatch(
                        HookEventType.PLUGIN_UPDATED,
                        payload={
                            "plugin_id": plugin_id,
                            "old_version": old_rec.manifest.version,
                            "new_version": new_manifest.version,
                        },
                    )
                return res
            except Exception:
                # Rollback to prior safe record
                self._records[plugin_id] = old_rec
                raise
        return updated_installed

    async def uninstall(self, plugin_id: str) -> bool:
        rec = self._records.get(plugin_id)
        if rec is None:
            return False
        if (
            self.transaction_bridge is not None
            and self.transaction_bridge.has_unresolved_effects()
            and rec.registered_mcp_servers
        ):
            raise PluginSecurityError(
                f"Cannot uninstall plugin {plugin_id!r} while unresolved UNKNOWN transaction effects exist"
            )
        if rec.lifecycle_status is PluginStatus.ENABLED:
            await self.disable(plugin_id)
        for srv_id in rec.registered_mcp_servers:
            self.mcp_manager.unregister_server(srv_id)
        del self._records[plugin_id]
        return True
