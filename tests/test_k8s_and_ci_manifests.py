from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
K8S_ROOT = ROOT / "k8s"


def _read_yaml_documents(path: Path) -> list[dict[str, Any]]:
    documents = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
    return [document for document in documents if document is not None]


def test_kubernetes_manifests_parse_and_deployments_are_bounded() -> None:
    yaml_files = sorted(K8S_ROOT.rglob("*.yaml"))
    assert yaml_files
    resource_count = 0

    for path in yaml_files:
        documents = _read_yaml_documents(path)
        assert documents, f"{path.relative_to(ROOT)} has no YAML documents"
        for document in documents:
            assert isinstance(document, dict)
            assert document.get("apiVersion")
            assert document.get("kind")
            if document["kind"] == "Kustomization":
                assert path.name == "kustomization.yaml"
                assert document.get("resources")
                continue

            resource_count += 1
            metadata = document.get("metadata", {})
            assert metadata.get("name")
            if document["kind"] == "Namespace":
                assert metadata["name"] == "idea-validator"
                continue

            assert metadata.get("namespace") == "idea-validator"
            if document["kind"] != "Deployment":
                continue

            containers = document["spec"]["template"]["spec"]["containers"]
            assert containers
            for container in containers:
                resources = container.get("resources", {})
                assert resources.get("requests"), metadata["name"]
                assert resources.get("limits"), metadata["name"]
                assert container.get("readinessProbe"), metadata["name"]
                assert container.get("livenessProbe"), metadata["name"]

            if metadata["name"] in {"verdict", "tools", "kb", "analyst"}:
                for container in containers:
                    assert container["readinessProbe"]["httpGet"]["path"] == "/ready"
                    assert container["livenessProbe"]["httpGet"]["path"] == "/health"

    assert resource_count > 0


def test_member_one_dockerfiles_are_multistage_nonroot_and_ported() -> None:
    expected_ports = {
        "verdict": 8005,
        "tools": 8002,
        "kb": 8003,
        "analyst": 8004,
    }
    for service, port in expected_ports.items():
        dockerfile = ROOT / "services" / service / "Dockerfile"
        assert dockerfile.is_file()
        content = dockerfile.read_text(encoding="utf-8")
        from_lines = [
            line.casefold()
            for line in content.splitlines()
            if line.strip().casefold().startswith("from ")
        ]
        assert len(from_lines) >= 2
        assert all("python:3.12-slim" in line for line in from_lines)
        assert "USER appuser" in content
        assert f"EXPOSE {port}" in content


def test_workflows_and_jenkinsfile_include_expected_pipeline_steps() -> None:
    workflows = ROOT / ".github" / "workflows"
    ci_path = workflows / "ci.yml"
    nightly_path = workflows / "nightly-eval.yml"
    ci = yaml.load(ci_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    nightly = yaml.load(
        nightly_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    assert isinstance(ci, dict) and isinstance(nightly, dict)
    assert "main" in ci["on"]["push"]["branches"]
    assert "main" in ci["on"]["pull_request"]["branches"]

    ci_text = ci_path.read_text(encoding="utf-8").casefold()
    nightly_text = nightly_path.read_text(encoding="utf-8").casefold()
    for tool in ("ruff check .", "mypy services libs jobs", "pytest services jobs tests"):
        assert tool in ci_text
    assert "kubeconform" in ci_text
    assert "docker build" in ci_text
    assert "jobs.evaluation.eval_harness" in nightly_text
    assert "jobs.evaluation.drift_report" in nightly_text
    assert "upload-artifact" in nightly_text

    jenkins_path = ROOT / "Jenkinsfile"
    jenkins = jenkins_path.read_text(encoding="utf-8")
    assert "pipeline {" in jenkins
    assert jenkins.count("{") == jenkins.count("}")
    for step in ("ruff check .", "mypy services libs jobs", "pytest services jobs tests"):
        assert step in jenkins
    assert "kubeconform" in jenkins
    assert "docker build" in jenkins
    assert "jobs.evaluation.eval_harness" in jenkins
