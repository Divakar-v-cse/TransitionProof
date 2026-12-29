"""Dependency graph analysis over ``InfraDependency`` rows.

An edge ``source -> target`` means "source depends on target" (web server -> application
server -> database -> storage). All answers here are computed from the graph itself:
cycles, missing dependencies, upstream/downstream closures and the components whose failure
would affect the most other components.
"""

from __future__ import annotations

from collections import deque

from app.core.migration_enums import ResourceType

_COLOR_WHITE, _COLOR_GRAY, _COLOR_BLACK = 0, 1, 2


def _index(resources: list) -> dict[int, object]:
    return {resource.id: resource for resource in resources}


def adjacency(resources: list, dependencies: list) -> dict[int, list[int]]:
    """Map node id -> ids it depends on (edges to nodes that exist in ``resources``)."""
    known = {resource.id for resource in resources}
    graph: dict[int, list[int]] = {resource.id: [] for resource in resources}
    for dependency in dependencies:
        if dependency.source_id in known and dependency.target_id in known:
            graph[dependency.source_id].append(dependency.target_id)
    return graph


def _reverse(graph: dict[int, list[int]]) -> dict[int, list[int]]:
    reverse: dict[int, list[int]] = {node: [] for node in graph}
    for source, targets in graph.items():
        for target in targets:
            reverse[target].append(source)
    return reverse


def _reachable(start: int, graph: dict[int, list[int]]) -> set[int]:
    seen: set[int] = set()
    queue = deque(graph.get(start, []))
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        queue.extend(graph.get(node, []))
    return seen


def upstream_ids(resources: list, dependencies: list, resource_id: int) -> set[int]:
    """Everything ``resource_id`` depends on, directly or transitively."""
    return _reachable(resource_id, adjacency(resources, dependencies))


def downstream_ids(resources: list, dependencies: list, resource_id: int) -> set[int]:
    """Everything that depends on ``resource_id``, directly or transitively."""
    graph = adjacency(resources, dependencies)
    return _reachable(resource_id, _reverse(graph))


def find_cycles(resources: list, dependencies: list, limit: int = 20) -> list[list[str]]:
    """Return up to ``limit`` cycles as lists of resource names (first repeated last)."""
    names = {resource.id: resource.name for resource in resources}
    graph = adjacency(resources, dependencies)
    color: dict[int, int] = {node: _COLOR_WHITE for node in graph}
    stack: list[int] = []
    cycles: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()

    def visit(node: int) -> None:
        color[node] = _COLOR_GRAY
        stack.append(node)
        for neighbour in graph.get(node, []):
            if color.get(neighbour) == _COLOR_GRAY:
                start = stack.index(neighbour)
                cycle_ids = stack[start:] + [neighbour]
                key = tuple(sorted(names.get(item, str(item)) for item in cycle_ids[:-1]))
                if key not in seen and len(cycles) < limit:
                    seen.add(key)
                    cycles.append([names.get(item, str(item)) for item in cycle_ids])
            elif color.get(neighbour) == _COLOR_WHITE:
                visit(neighbour)
        stack.pop()
        color[node] = _COLOR_BLACK

    for node in sorted(graph):
        if color[node] == _COLOR_WHITE:
            visit(node)
    return cycles


def missing_dependencies(resources: list, dependencies: list) -> list[dict]:
    """Applications that have no dependency path to any data store (database or storage)."""
    graph = adjacency(resources, dependencies)
    by_id = _index(resources)
    findings: list[dict] = []
    for resource in resources:
        if _value(resource.resource_type) != ResourceType.APPLICATION.value:
            continue
        targets = _reachable(resource.id, graph)
        reaches_store = any(
            _value(by_id[target].resource_type)
            in {ResourceType.DATABASE.value, ResourceType.STORAGE.value}
            for target in targets
            if target in by_id
        )
        if not graph.get(resource.id):
            findings.append(
                {
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "side": _value(resource.side),
                    "reason": "no dependencies recorded",
                }
            )
        elif not reaches_store:
            findings.append(
                {
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "side": _value(resource.side),
                    "reason": "no dependency path to a database or storage resource",
                }
            )
    return findings


def high_impact_components(resources: list, dependencies: list, top: int = 5) -> list[dict]:
    """Components with the most transitive dependents (excluding themselves)."""
    graph = adjacency(resources, dependencies)
    reverse = _reverse(graph)
    ranked = []
    for resource in resources:
        affected = _reachable(resource.id, reverse)
        if affected:
            ranked.append(
                {
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "resource_type": _value(resource.resource_type),
                    "affected_count": len(affected),
                }
            )
    ranked.sort(key=lambda item: (-item["affected_count"], item["resource_name"]))
    return ranked[:top]


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def summarise(resources: list, dependencies: list) -> dict:
    """Everything the dependency-graph endpoint returns, plus the derived highlights."""
    by_id = _index(resources)
    edges = [
        {
            "id": dependency.id,
            "source_id": dependency.source_id,
            "source_name": by_id[dependency.source_id].name,
            "target_id": dependency.target_id,
            "target_name": by_id[dependency.target_id].name,
            "dependency_type": dependency.dependency_type,
        }
        for dependency in dependencies
        if dependency.source_id in by_id and dependency.target_id in by_id
    ]
    return {
        "nodes": len(resources),
        "edges": len(edges),
        "dependencies": edges,
        "cycles": find_cycles(resources, dependencies),
        "missing_dependencies": missing_dependencies(resources, dependencies),
        "high_impact": high_impact_components(resources, dependencies),
    }
