# Packs already-validated blocks into one chunk: one MultiMeshInstance3D per (type, rotation
# parity, material) group, so each group draws with one call per mesh surface, and one
# StaticBody3D holding one box shape per block (one physics body for the whole chunk).
#
# Only give it blocks that passed python/tongue_blocks/stability.py check(); it does no
# stability checking itself. A static chunk never falls, which is why validation comes first.
#
# UNRUN: written without a Godot install; check in Godot 4.4+ before relying on it.
extends RefCounted

const Blocks = preload("res://blocks.gd")


static func compile(blocks: Array, chunk_name: String = "Chunk") -> Node3D:
	var chunk := Node3D.new()
	chunk.name = chunk_name
	var groups := {}  # key "type:rotparity:mat" -> Array of block dicts
	for b in blocks:
		var key := "%d:%d:%d" % [int(b["type"]), int(b["rot"]) % 2, int(b["mat"])]
		if not groups.has(key):
			groups[key] = []
		groups[key].append(b)

	for key in groups.keys():
		var items: Array = groups[key]
		var first: Dictionary = items[0]
		var mesh := BoxMesh.new()
		mesh.size = Vector3(Blocks.size_of(first))
		var mat := StandardMaterial3D.new()
		mat.albedo_color = Blocks.COLORS[int(first["mat"])]
		mesh.material = mat
		var mm := MultiMesh.new()
		mm.transform_format = MultiMesh.TRANSFORM_3D
		mm.mesh = mesh
		mm.instance_count = items.size()   # set after mesh/format: they cannot change once count > 0
		for i in items.size():
			mm.set_instance_transform(i, Transform3D(Basis(), Blocks.center_of(items[i])))
		var mmi := MultiMeshInstance3D.new()
		mmi.name = "MM_" + key.replace(":", "_")
		mmi.multimesh = mm
		chunk.add_child(mmi)

	var body := StaticBody3D.new()
	body.name = "Collision"
	chunk.add_child(body)
	for i in blocks.size():
		var cs := CollisionShape3D.new()
		var box := BoxShape3D.new()
		box.size = Vector3(Blocks.size_of(blocks[i]))
		cs.shape = box
		cs.position = Blocks.center_of(blocks[i])
		body.add_child(cs)
	return chunk


# Set owner on every descendant so ResourceSaver keeps them in a PackedScene.
static func set_owner_recursive(node: Node, owner: Node) -> void:
	for c in node.get_children():
		c.owner = owner
		set_owner_recursive(c, owner)
