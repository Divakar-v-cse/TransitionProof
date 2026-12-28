"""Static checks for the Infrastructure Operations labs.

These tests do not need Docker, systemd or a Linux host: they validate the shell scripts
with bash -n / shellcheck when those tools exist, parse every YAML/JSON lab file, and
assert that the documentation covers the required sections and keywords.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LABS = ROOT / "labs"
LINUX_SCRIPTS = sorted((LABS / "linux-ops").glob("*.sh"))
MONITORING = LABS / "monitoring"


def _find_bash() -> str | None:
    found = shutil.which("bash")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\Git\bin\bash.exe",
        "/bin/bash",
        "/usr/bin/bash",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def _find_shellcheck() -> str | None:
    found = shutil.which("shellcheck")
    if found:
        return found
    # Installed as a dev tool in the backend virtualenv on this machine.
    venv = ROOT / "backend" / ".venv" / "Scripts" / "shellcheck.exe"
    if venv.exists():
        return str(venv)
    return None


# --------------------------------------------------------------------------- shell lab
def test_linux_lab_has_the_expected_scripts() -> None:
    names = {script.name for script in LINUX_SCRIPTS}
    assert {"health_check.sh", "process_top.sh", "service_check.sh", "user_audit.sh"} <= names


@pytest.mark.parametrize("script", LINUX_SCRIPTS, ids=lambda p: p.name)
def test_shell_script_parses(script: Path) -> None:
    bash = _find_bash()
    if not bash:
        pytest.skip("bash is not available on this runner")
    result = subprocess.run(
        [bash, "-n", script.as_posix()], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_shell_scripts_pass_shellcheck() -> None:
    shellcheck = _find_shellcheck()
    if not shellcheck:
        pytest.skip("shellcheck is not installed")
    files = [script.as_posix() for script in LINUX_SCRIPTS]
    result = subprocess.run(
        [shellcheck, "--severity=warning", *files], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_health_check_script_measures_real_sources() -> None:
    text = (LABS / "linux-ops" / "health_check.sh").read_text(encoding="utf-8")
    for needle in ("/proc/stat", "/proc/meminfo", "MemAvailable", "df -P", "exit"):
        assert needle in text


# --------------------------------------------------------------------------- monitoring
def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_monitoring_compose_is_wired_and_has_healthchecks() -> None:
    compose = _load_yaml(MONITORING / "docker-compose.yml")
    services = compose["services"]
    assert {"prometheus", "grafana", "node-exporter", "blackbox-exporter"} <= set(services)
    for name in ("prometheus", "grafana", "blackbox-exporter"):
        assert "healthcheck" in services[name], f"{name} has no healthcheck"
    assert services["grafana"]["depends_on"]["prometheus"]["condition"] == "service_healthy"
    assert any(str(p).endswith("9090:9090") for p in services["prometheus"]["ports"])
    assert any(str(p).endswith("3000:3000") for p in services["grafana"]["ports"])
    assert "host.docker.internal:host-gateway" in services["blackbox-exporter"]["extra_hosts"]
    # The Grafana admin password must not be a literal in the file other than a placeholder.
    password = services["grafana"]["environment"]["GF_SECURITY_ADMIN_PASSWORD"]
    assert password.startswith("${GRAFANA_ADMIN_PASSWORD:-")


def test_prometheus_scrapes_host_and_application_probe() -> None:
    config = _load_yaml(MONITORING / "prometheus" / "prometheus.yml")
    jobs = {job["job_name"]: job for job in config["scrape_configs"]}
    assert "/etc/prometheus/alerts.yml" in config["rule_files"]
    assert {"prometheus", "node-exporter", "blackbox-http"} <= set(jobs)
    assert jobs["node-exporter"]["static_configs"][0]["targets"] == ["node-exporter:9100"]
    probe = jobs["blackbox-http"]
    assert probe["metrics_path"] == "/probe"
    assert probe["params"]["module"] == ["http_2xx"]
    assert probe["static_configs"][0]["targets"][0].endswith("/api/v1/health")
    assert {"__param_target", "instance", "__address__"} <= {
        item["target_label"] for item in probe["relabel_configs"]
    }


def test_alert_rules_cover_the_required_resources() -> None:
    rules_doc = _load_yaml(MONITORING / "prometheus" / "alerts.yml")
    rules = [rule for group in rules_doc["groups"] for rule in group["rules"]]
    names = {rule["alert"] for rule in rules}
    required = {
        "TransitionProofApiDown",
        "TransitionProofApiSlow",
        "NodeExporterDown",
        "HostHighCpuLoad",
        "HostCriticalCpuLoad",
        "HostHighMemoryUsage",
        "HostDiskSpaceLow",
        "HostDiskSpaceCritical",
    }
    assert required <= names
    allowed_metrics = {
        "probe_success",
        "probe_duration_seconds",
        "up",
        "node_cpu_seconds_total",
        "node_memory_MemAvailable_bytes",
        "node_memory_MemTotal_bytes",
        "node_filesystem_avail_bytes",
        "node_filesystem_size_bytes",
    }
    for rule in rules:
        assert rule["expr"].strip(), rule["alert"]
        assert rule.get("for"), f"{rule['alert']} has no 'for' duration"
        assert rule["labels"]["severity"] in {"warning", "critical"}
        assert rule["annotations"]["summary"]
        assert any(metric in rule["expr"] for metric in allowed_metrics), rule["alert"]


def test_every_alert_runbook_anchor_exists_in_the_monitoring_readme() -> None:
    rules_doc = _load_yaml(MONITORING / "prometheus" / "alerts.yml")
    readme = (MONITORING / "README.md").read_text(encoding="utf-8")
    anchors = {
        re.sub(r"[^\w\s-]", "", heading.lower()).strip().replace(" ", "-")
        for heading in re.findall(r"^### (.+)$", readme, flags=re.MULTILINE)
    }
    for group in rules_doc["groups"]:
        for rule in group["rules"]:
            runbook = rule["annotations"].get("runbook", "")
            assert "#runbook-" in runbook, f"{rule['alert']} has no runbook link"
            anchor = runbook.split("#", 1)[1]
            assert anchor in anchors, f"{rule['alert']} points at missing anchor {anchor}"


def test_grafana_dashboard_and_provisioning_are_consistent() -> None:
    dashboard = json.loads(
        (MONITORING / "grafana" / "dashboards" / "transitionproof-overview.json").read_text(
            encoding="utf-8"
        )
    )
    assert dashboard["uid"] == "transitionproof-overview"
    assert len(dashboard["panels"]) >= 8
    for panel in dashboard["panels"]:
        assert panel["datasource"]["uid"] == "prometheus"
        for target in panel["targets"]:
            assert target["expr"].strip()
    datasource = _load_yaml(
        MONITORING / "grafana" / "provisioning" / "datasources" / "datasources.yml"
    )
    assert datasource["datasources"][0]["uid"] == "prometheus"
    assert datasource["datasources"][0]["url"] == "http://prometheus:9090"
    provider = _load_yaml(MONITORING / "grafana" / "provisioning" / "dashboards" / "dashboards.yml")
    assert provider["providers"][0]["options"]["path"] == "/var/lib/grafana/dashboards"
    blackbox = _load_yaml(MONITORING / "blackbox" / "blackbox.yml")
    assert blackbox["modules"]["http_2xx"]["prober"] == "http"


def test_monitoring_readme_mentions_each_firing_method_and_limits() -> None:
    readme = (MONITORING / "README.md").read_text(encoding="utf-8")
    for needle in ("promtool", "Alertmanager", "Docker Desktop", "stress-ng", "fallocate"):
        assert needle in readme


# --------------------------------------------------------------------------- incidents
INCIDENT_SECTIONS = (
    "## Symptoms",
    "## Investigation",
    "## Root cause",
    "## Resolution",
    "## Verification",
    "## Prevention",
)


def test_there_are_at_least_five_complete_incidents() -> None:
    incidents = sorted((LABS / "incidents").glob("INC-*.md"))
    assert len(incidents) >= 5
    for path in incidents:
        text = path.read_text(encoding="utf-8")
        for section in INCIDENT_SECTIONS:
            assert section in text, f"{path.name} is missing {section}"
        assert "| Severity |" in text and "| Impact |" in text and "| Status |" in text


def test_incident_register_and_tickets_list_every_incident() -> None:
    ids = sorted(path.name[:7] for path in (LABS / "incidents").glob("INC-*.md"))
    readme = (LABS / "incidents" / "README.md").read_text(encoding="utf-8")
    tickets = (LABS / "incidents" / "tickets.md").read_text(encoding="utf-8")
    for incident_id in ids:
        assert incident_id in readme
        assert incident_id in tickets
    for column in ("Severity", "Impact", "Status", "Resolution notes"):
        assert column in tickets


def test_incident_topics_cover_the_required_scenarios() -> None:
    corpus = " ".join(
        path.read_text(encoding="utf-8").lower()
        for path in (LABS / "incidents").glob("INC-*.md")
    )
    for topic in ("cpu", "disk", "dns", "backup", "502", "permission denied"):
        assert topic in corpus


# --------------------------------------------------------------------------- networking
def test_networking_lab_covers_concepts_commands_and_exercises() -> None:
    text = (LABS / "networking" / "README.md").read_text(encoding="utf-8")
    for needle in (
        "subnet",
        "gateway",
        "DNS",
        "DHCP",
        "firewall",
        "ping",
        "ipconfig",
        "nslookup",
        "tracert",
        "traceroute",
        "ss -",
        "netstat",
        "curl",
        "### Answers",
    ):
        assert needle in text, f"networking README lacks {needle}"


def test_linux_readme_covers_users_permissions_and_ssh() -> None:
    text = (LABS / "linux-ops" / "README.md").read_text(encoding="utf-8")
    for needle in ("useradd", "usermod -aG", "chmod 640", "chown", "umask", "ssh-keygen",
                   "authorized_keys", "sshd -t", "journalctl"):
        assert needle in text
