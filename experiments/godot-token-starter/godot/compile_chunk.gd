# CLI: compile a JSON block list into a .tscn chunk.
#   godot --headless --path godot --script res://compile_chunk.gd -- in.json res://chunks/chunk_0.tscn
# in.json is either a list of {type,x,y,z,rot,mat} or greedy_sample.json from the trainer.
# UNRUN: written without a Godot install; check in Godot 4.4+ before relying on it.
extends SceneTree

const Compiler = preload("res://chunk_compiler.gd")


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		push_error("usage: -- <in.json> <out.tscn>")
		quit(1)
		return
	var text := FileAccess.get_file_as_string(args[0])
	var data = JSON.parse_string(text)
	var blocks: Array = []
	if typeof(data) == TYPE_ARRAY:
		blocks = data
	elif typeof(data) == TYPE_DICTIONARY and data.has("blocks"):
		blocks = data["blocks"]
	else:
		push_error("could not read blocks from " + args[0])
		quit(1)
		return
	var chunk: Node3D = Compiler.compile(blocks, "Chunk")
	Compiler.set_owner_recursive(chunk, chunk)
	var scene := PackedScene.new()
	var err := scene.pack(chunk)
	if err == OK:
		DirAccess.make_dir_recursive_absolute(args[1].get_base_dir())
		err = ResourceSaver.save(scene, args[1])
	chunk.free()
	print("saved %s (%d blocks), error %d" % [args[1], blocks.size(), err])
	quit(0 if err == OK else 1)
