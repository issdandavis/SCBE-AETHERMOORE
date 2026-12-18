# Block definitions. Must match python/tongue_blocks/schema.py.
# UNRUN: written without a Godot install; check in Godot 4.4+ before relying on it.
extends RefCounted

# type -> base size (x, y, z) in grid cells, before rotation
const TYPES := {
	0: Vector3i(1, 1, 1),  # cube
	1: Vector3i(3, 1, 1),  # beam (long axis x at rot 0/2, z at rot 1/3)
	2: Vector3i(2, 1, 2),  # slab
	3: Vector3i(1, 2, 1),  # pillar
}
# mat -> relative density (mass per cell)
const DENSITY := {0: 0.6, 1: 2.4, 2: 7.8}
const COLORS := {0: Color(0.62, 0.45, 0.26), 1: Color(0.55, 0.55, 0.58), 2: Color(0.35, 0.37, 0.42)}


static func size_of(b: Dictionary) -> Vector3i:
	var s: Vector3i = TYPES[int(b["type"])]
	if int(b["rot"]) % 2 == 1:
		s = Vector3i(s.z, s.y, s.x)
	return s


static func center_of(b: Dictionary) -> Vector3:
	var s := size_of(b)
	return Vector3(int(b["x"]), int(b["y"]), int(b["z"])) + Vector3(s) * 0.5


static func mass_of(b: Dictionary) -> float:
	var s := size_of(b)
	return float(DENSITY[int(b["mat"])]) * s.x * s.y * s.z
