"""Topology endpoint tests."""

import pytest
from sqlalchemy import select

from app import crud, models
from app.routers.topology import (
    get_nodes,
    get_edges,
    EDGE_KIND_CABLE,
    EDGE_KIND_INTERFACE,
    EDGE_KIND_VM_HOST,
    EDGE_KIND_VLAN,
)


@pytest.mark.asyncio
async def test_topology_empty(session):
    """Empty database -> empty graph."""
    nodes = await get_nodes(session)
    assert nodes == []
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    assert edges == []


@pytest.mark.asyncio
async def test_cable_edge_one_cable(session):
    """One cable between two devices yields exactly one edge."""
    # Create two network devices
    nd1 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW1"})
    nd2 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW2"})
    # Create ports for each
    port1 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd1.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    port2 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd2.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    # Create a cable linking the ports (new schema)
    cable = await crud.create_item(session, models.Cable, {
        "a_port_id": port1.id,
        "b_port_id": port2.id,
        "label": "test cable",
    })
    # Get nodes (should include both devices)
    nodes = await get_nodes(session)
    node_ids = {n["id"] for n in nodes}
    assert f"network-devices-{nd1.id}" in node_ids
    assert f"network-devices-{nd2.id}" in node_ids
    # Get cable edges
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    assert len(edges) == 1
    edge = edges[0]
    assert edge["kind"] == EDGE_KIND_CABLE
    assert edge["label"] == "test cable" or edge["label"] is None
    assert {edge["source"], edge["target"]} == {f"network-devices-{nd1.id}", f"network-devices-{nd2.id}"}
    # Ensure no duplicate edges
    edges_all = await get_edges(session, nodes, [EDGE_KIND_CABLE, EDGE_KIND_INTERFACE, EDGE_KIND_VM_HOST, EDGE_KIND_VLAN])
    assert len(edges_all) == 1


@pytest.mark.asyncio
async def test_cable_edge_missing_port_skipped(session):
    """Cable where one port's owner does not map to a node is ignored."""
    nd = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW"})
    port1 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    # Port with owner_type that does not map to a known slug
    port2 = await crud.create_item(session, models.Port, {
        "owner_type": "unknown",
        "owner_id": 999,
        "port_name": "eth1",
        "port_kind": "rj45",
    })
    cable = await crud.create_item(session, models.Cable, {
        "a_port_id": port1.id,
        "b_port_id": port2.id,
        "label": "dangling",
    })
    nodes = await get_nodes(session)
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    # Should be ignored because port2's owner_type "unknown" does not map to a node
    assert len(edges) == 0


@pytest.mark.asyncio
async def test_interface_edge(session):
    """DeviceInterface connected_* fields create an edge."""
    nd = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW"})
    ps = await crud.create_item(session, models.PhysicalServer, {"vf_long_name": "SRV"})
    # Create interface owned by network device, connected to physical server
    iface = await crud.create_item(session, models.DeviceInterface, {
        "owner_device_type": "network-devices",
        "owner_device_id": nd.id,
        "port_number": 1,
        "description": "uplink",
        "connected_device_type": "physical-servers",
        "connected_device_id": ps.id,
        "connected_port": "nic1",
    })
    nodes = await get_nodes(session)
    edges = await get_edges(session, nodes, [EDGE_KIND_INTERFACE])
    assert len(edges) == 1
    edge = edges[0]
    assert edge["kind"] == EDGE_KIND_INTERFACE
    assert edge["source"] == f"network-devices-{nd.id}"
    assert edge["target"] == f"physical-servers-{ps.id}"
    assert edge["label"] == "uplink"


@pytest.mark.asyncio
async def test_vm_host_edge(session):
    """VirtualMachine.host_server_id creates an edge."""
    host = await crud.create_item(session, models.PhysicalServer, {"vf_long_name": "HOST"})
    vm = await crud.create_item(session, models.VirtualMachine, {
        "vf_long_name": "VM",
        "host_server_id": host.id,
    })
    nodes = await get_nodes(session)
    edges = await get_edges(session, nodes, [EDGE_KIND_VM_HOST])
    assert len(edges) == 1
    edge = edges[0]
    assert edge["kind"] == EDGE_KIND_VM_HOST
    assert edge["source"] == f"virtual-machines-{vm.id}"
    assert edge["target"] == f"physical-servers-{host.id}"


@pytest.mark.asyncio
async def test_vlan_edge(session):
    """InterfaceVlanMembership creates edge between interface owner and VLAN."""
    site = await crud.create_item(session, models.Site, {"simple_name": "S1"})
    nd = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW"})
    vlan = await crud.create_item(session, models.Vlan, {"vlan_id": 100, "site_id": site.id})
    iface = await crud.create_item(session, models.DeviceInterface, {
        "owner_device_type": "network-devices",
        "owner_device_id": nd.id,
        "port_number": 1,
    })
    mem = await crud.create_item(session, models.InterfaceVlanMembership, {
        "interface_id": iface.id,
        "vlan_id": vlan.id,
        "tagged": True,
    })
    nodes = await get_nodes(session, edge_kinds=[EDGE_KIND_VLAN])
    # Ensure VLAN node is present
    vlan_node = next((n for n in nodes if n["type"] == "vlans"), None)
    assert vlan_node is not None
    edges = await get_edges(session, nodes, [EDGE_KIND_VLAN])
    assert len(edges) == 1
    edge = edges[0]
    assert edge["kind"] == EDGE_KIND_VLAN
    assert edge["source"] == f"network-devices-{nd.id}"
    assert edge["target"] == vlan_node["id"]
    assert edge["label"] == "tagged"


@pytest.mark.asyncio
async def test_filters(session):
    """Site and rack filters restrict nodes and edges."""
    site1 = await crud.create_item(session, models.Site, {"simple_name": "S1"})
    site2 = await crud.create_item(session, models.Site, {"simple_name": "S2"})
    rack1 = await crud.create_item(session, models.Rack, {"site_id": site1.id, "total_units": 42})
    rack2 = await crud.create_item(session, models.Rack, {"site_id": site2.id, "total_units": 42})
    nd1 = await crud.create_item(session, models.NetworkDevice, {
        "vf_long_name": "SW1",
        "site_id": site1.id,
        "rack_id": rack1.id,
    })
    nd2 = await crud.create_item(session, models.NetworkDevice, {
        "vf_long_name": "SW2",
        "site_id": site2.id,
        "rack_id": rack2.id,
    })
    # Create a cable between them (cross‑site) – should be excluded when filtering by site1
    port1 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd1.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    port2 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd2.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    cable = await crud.create_item(session, models.Cable, {
        "a_port_id": port1.id,
        "b_port_id": port2.id,
    })
    # Filter by site1
    nodes = await get_nodes(session, site_id=site1.id)
    node_ids = {n["id"] for n in nodes}
    assert f"network-devices-{nd1.id}" in node_ids
    assert f"network-devices-{nd2.id}" not in node_ids
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    # Edge should be excluded because one endpoint missing from node set
    assert len(edges) == 0
@pytest.mark.asyncio
async def test_topology_limit(session):
    """Limit parameter caps the number of nodes returned."""
    # Create three network devices
    nd1 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW1"})
    nd2 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW2"})
    nd3 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW3"})
    nodes = await get_nodes(session, limit=2)
    assert len(nodes) == 2
    # Ensure nodes are sorted by id (ascending)
    node_ids = [n["id"] for n in nodes]
    sorted_ids = sorted(node_ids)
    assert node_ids == sorted_ids
    # Ensure the two smallest ids are returned (since limit picks first after sorting)
    all_ids = [f"network-devices-{nd1.id}", f"network-devices-{nd2.id}", f"network-devices-{nd3.id}"]
    expected = sorted(all_ids)[:2]
    assert set(node_ids) == set(expected)

@pytest.mark.asyncio
async def test_cable_edge_no_double_count(session):
    """Cable with both new (a_port_id/b_port_id) and legacy (port_a_*/port_b_*) columns yields a single edge."""
    nd1 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW1"})
    nd2 = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW2"})
    port1 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd1.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    port2 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd2.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    cable = await crud.create_item(session, models.Cable, {
        "a_port_id": port1.id,
        "b_port_id": port2.id,
        "port_a_type": "network-devices",
        "port_a_id": nd1.id,
        "port_b_type": "network-devices",
        "port_b_id": nd2.id,
        "label": "double columns",
    })
    nodes = await get_nodes(session)
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    assert len(edges) == 1

@pytest.mark.asyncio
async def test_rack_filter(session):
    """Rack filter restricts nodes and edges."""
    site = await crud.create_item(session, models.Site, {"simple_name": "S1"})
    rack1 = await crud.create_item(session, models.Rack, {"site_id": site.id, "total_units": 42})
    rack2 = await crud.create_item(session, models.Rack, {"site_id": site.id, "total_units": 42})
    nd1 = await crud.create_item(session, models.NetworkDevice, {
        "vf_long_name": "SW1",
        "site_id": site.id,
        "rack_id": rack1.id,
    })
    nd2 = await crud.create_item(session, models.NetworkDevice, {
        "vf_long_name": "SW2",
        "site_id": site.id,
        "rack_id": rack2.id,
    })
    # Create a cable between them (cross‑rack) – should be excluded when filtering by rack1
    port1 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd1.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    port2 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd2.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    cable = await crud.create_item(session, models.Cable, {
        "a_port_id": port1.id,
        "b_port_id": port2.id,
    })
    # Filter by rack1
    nodes = await get_nodes(session, rack_id=rack1.id)
    node_ids = {n["id"] for n in nodes}
    assert f"network-devices-{nd1.id}" in node_ids
    assert f"network-devices-{nd2.id}" not in node_ids
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    # Edge should be excluded because one endpoint missing from node set
    assert len(edges) == 0

@pytest.mark.asyncio
async def test_device_type_filter(session):
    """Device type filter restricts nodes to a single slug."""
    nd = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW"})
    ps = await crud.create_item(session, models.PhysicalServer, {"vf_long_name": "SRV"})
    nodes = await get_nodes(session, device_type="network-devices")
    node_ids = {n["id"] for n in nodes}
    assert f"network-devices-{nd.id}" in node_ids
    assert f"physical-servers-{ps.id}" not in node_ids
    # Ensure edges are limited to those nodes
    edges = await get_edges(session, nodes, [EDGE_KIND_INTERFACE])
    # No edges expected because no connections
    assert len(edges) == 0

@pytest.mark.asyncio
async def test_self_loop_cable_edge(session):
    """Cable with same device at both ends is filtered out."""
    nd = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW"})
    port1 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd.id,
        "port_name": "eth0",
        "port_kind": "rj45",
    })
    port2 = await crud.create_item(session, models.Port, {
        "owner_type": "network-devices",
        "owner_id": nd.id,
        "port_name": "eth1",
        "port_kind": "rj45",
    })
    cable = await crud.create_item(session, models.Cable, {
        "a_port_id": port1.id,
        "b_port_id": port2.id,
        "label": "self-loop",
    })
    nodes = await get_nodes(session)
    edges = await get_edges(session, nodes, [EDGE_KIND_CABLE])
    # Self‑loop cable should be filtered out
    assert len(edges) == 0


@pytest.mark.asyncio
async def test_interface_self_loop_is_filtered(session):
    """An interface connected back to its own owner must not produce an edge.

    The write path already refuses a self-connecting cable (crud raises 400), so
    this row is inserted directly — the point is that edge derivation is safe
    even if such a row exists (imports, legacy data, a future write path).
    """
    nd = await crud.create_item(session, models.NetworkDevice, {"vf_long_name": "SW"})
    session.add(
        models.DeviceInterface(
            network_device_id=nd.id,
            port_number=1,
            connected_device_type="network-devices",
            connected_device_id=nd.id,
        )
    )
    await session.flush()

    nodes = await get_nodes(session)
    edges = await get_edges(session, nodes, [EDGE_KIND_INTERFACE])
    assert edges == []


@pytest.mark.asyncio
async def test_vm_host_edges_are_bounded_to_the_node_set(session):
    """Edge derivation never walks VMs outside the returned node set.

    This is the regression guard for the unbounded edge scan: a request whose
    node set excludes a VM must not produce (or even read) an edge for it.
    """
    host = await crud.create_item(session, models.PhysicalServer, {"vf_long_name": "SRV"})
    vm_in = await crud.create_item(
        session, models.VirtualMachine, {"vf_long_name": "VM-IN", "host_server_id": host.id}
    )
    vm_out = await crud.create_item(
        session, models.VirtualMachine, {"vf_long_name": "VM-OUT", "host_server_id": host.id}
    )

    nodes = [
        n for n in await get_nodes(session) if n["id"] != f"virtual-machines-{vm_out.id}"
    ]
    edges = await get_edges(session, nodes, [EDGE_KIND_VM_HOST])

    sources = {e["source"] for e in edges}
    assert f"virtual-machines-{vm_in.id}" in sources
    assert f"virtual-machines-{vm_out.id}" not in sources