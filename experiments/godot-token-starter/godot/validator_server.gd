# Headless physics settle server (JSON lines over TCP). Protocol: see python/tongue_blocks/bridge.py.
#
# Run (Godot 4.4+):
#   godot --headless --path godot --fixed-fps 60 --script res://validator_server.gd -- --port 5055
#
# --fixed-fps 60 makes every main-loop frame advance one 60 Hz physics tick as fast as the
# CPU allows instead of waiting for wall-clock time. --headless uses a dummy renderer, which
# is fine here because this server only reads physics state; it renders nothing.
#
# This is a sanity check on the exact Python checker, not the training signal: Godot Physics
# and Jolt are not guaranteed to match across machines or thread counts. project.godot keeps
# physics on the main thread so runs repeat on one machine.
#
# UNRUN: written without a Godot install; check in Godot 4.4+ before relying on it.
extends SceneTree

const Blocks = preload("res://blocks.gd")

var server := TCPServer.new()
var peer: StreamPeerTCP = null
var inbuf := ""
var queue: Array = []          # parsed requests waiting to run
var world: Node3D = null       # current settle scene
var bodies: Array = []
var starts: Array = []
var ticks_left := 0
var ticks_total := 0


func _initialize() -> void:
	var port := 5055
	var args := OS.get_cmdline_user_args()
	for i in args.size():
		if args[i] == "--port" and i + 1 < args.size():
			port = int(args[i + 1])
	var err := server.listen(port, "127.0.0.1")
	if err != OK:
		push_error("listen failed on port %d (error %d)" % [port, err])
		quit(1)
		return
	print("validator_server listening on 127.0.0.1:%d" % port)


func _process(_delta: float) -> bool:
	if peer == null and server.is_connection_available():
		peer = server.take_connection()
	if peer != null:
		_read_peer()
	if world == null and not queue.is_empty():
		_start(queue.pop_front())
	return false


func _physics_process(_delta: float) -> bool:
	if world != null and ticks_left > 0:
		ticks_left -= 1
		if ticks_left == 0:
			_finish_settle()
	return false


func _read_peer() -> void:
	peer.poll()
	if peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		peer = null
		inbuf = ""
		return
	var n := peer.get_available_bytes()
	if n > 0:
		var res: Array = peer.get_data(n)
		if res[0] == OK:
			inbuf += (res[1] as PackedByteArray).get_string_from_utf8()
	while inbuf.find("\n") >= 0:
		var idx := inbuf.find("\n")
		var line := inbuf.substr(0, idx)
		inbuf = inbuf.substr(idx + 1)
		var msg = JSON.parse_string(line)
		if typeof(msg) != TYPE_DICTIONARY:
			_send({"ok": false, "error": "bad json"})
		else:
			queue.append(msg)


func _send(d: Dictionary) -> void:
	if peer != null:
		peer.put_data((JSON.stringify(d) + "\n").to_utf8_buffer())


func _start(msg: Dictionary) -> void:
	match str(msg.get("cmd", "")):
		"ping":
			var v := Engine.get_version_info()
			_send({"ok": true, "engine": str(ProjectSettings.get_setting("physics/3d/physics_engine")),
				"version": str(v["string"])})
		"quit":
			_send({"ok": true})
			quit(0)
		"settle":
			_build(msg.get("blocks", []), int(msg.get("ticks", 240)))
		_:
			_send({"ok": false, "error": "unknown cmd"})


func _build(blocks: Array, ticks: int) -> void:
	world = Node3D.new()
	root.add_child(world)
	var ground := StaticBody3D.new()
	var gshape := CollisionShape3D.new()
	var gbox := BoxShape3D.new()
	gbox.size = Vector3(200, 1, 200)
	gshape.shape = gbox
	ground.add_child(gshape)
	ground.position = Vector3(0, -0.5, 0)
	world.add_child(ground)
	bodies.clear()
	starts.clear()
	for b in blocks:
		var body := RigidBody3D.new()
		body.mass = Blocks.mass_of(b)
		var cs := CollisionShape3D.new()
		var box := BoxShape3D.new()
		box.size = Vector3(Blocks.size_of(b))
		cs.shape = box
		body.add_child(cs)
		body.position = Blocks.center_of(b)
		world.add_child(body)
		bodies.append(body)
		starts.append(body.position)
	ticks_total = maxi(ticks, 1)
	ticks_left = ticks_total


func _finish_settle() -> void:
	var disp: Array = []
	var tilt: Array = []
	var max_d := 0.0
	var max_t := 0.0
	for i in bodies.size():
		var body: RigidBody3D = bodies[i]
		var d := body.global_position.distance_to(starts[i])
		var t := rad_to_deg(body.global_transform.basis.y.normalized().angle_to(Vector3.UP))
		disp.append(d)
		tilt.append(t)
		max_d = maxf(max_d, d)
		max_t = maxf(max_t, t)
	_send({"ok": true, "max_disp": max_d, "max_tilt_deg": max_t, "disp": disp,
		"tilt_deg": tilt, "ticks": ticks_total})
	world.queue_free()
	world = null
	bodies.clear()
	starts.clear()
