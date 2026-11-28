import Std.Tactic

namespace SCBE

/-- Abstract action model for the deployment ratchet. -/
inductive DeploymentAction where
  | load
  | unload
  deriving DecidableEq, Repr

/-- ALLOW is deliberately unavailable during preflight and execution. -/
inductive DeploymentDecision where
  | allow
  | quarantine
  | deny
  deriving DecidableEq, Repr

/-- Java instrumentation is useful but is not a root-resistant boundary. -/
inductive DeploymentRuntime where
  | kernelBpf
  | javaAgent
  deriving DecidableEq, Repr

inductive AssuranceScope where
  | kernelEnforcement
  | mitigationOnly
  deriving DecidableEq, Repr

def assuranceScope : DeploymentRuntime → AssuranceScope
  | .kernelBpf => .kernelEnforcement
  | .javaAgent => .mitigationOnly

/-- Persistent receiver state. Floors never come from the requesting packet. -/
structure DeploymentState where
  sequence : Nat
  policyFloor : Nat
  artifactFloor : Nat
  artifactLoaded : Bool
  nonceConsumed : Bool
  unsettled : Bool
  deriving DecidableEq, Repr

structure DeploymentIntent where
  action : DeploymentAction
  sequence : Nat
  policyVersion : Nat
  artifactGeneration : Nat
  uniquePrincipals : Nat
  ownerApproved : Bool
  operatorApproved : Bool
  digestPinned : Bool
  targetBound : Bool
  contextBound : Bool
  deriving DecidableEq, Repr

/-- Host-computed evidence. These fields are not assertions accepted from a caller. -/
structure DeploymentEvidence where
  verifierAccepted : Bool
  targetPinned : Bool
  pcrsPinned : Bool
  expectedStateMatched : Bool
  initEnforced : Bool
  deriving DecidableEq, Repr

def artifactFresh (s : DeploymentState) (i : DeploymentIntent) : Bool :=
  match i.action with
  | .load => decide (s.artifactFloor < i.artifactGeneration)
  | .unload => s.artifactLoaded && decide (i.artifactGeneration = s.artifactFloor)

def preflightReady (s : DeploymentState) (i : DeploymentIntent) : Bool :=
  (!s.nonceConsumed) &&
  (!s.unsettled) &&
  decide (i.sequence = s.sequence + 1) &&
  decide (s.policyFloor ≤ i.policyVersion) &&
  artifactFresh s i &&
  decide (2 ≤ i.uniquePrincipals) &&
  i.ownerApproved &&
  i.operatorApproved &&
  i.digestPinned &&
  i.targetBound &&
  i.contextBound

/-- Beginning consumes the one-shot nonce and locks the target, but advances no floor. -/
def beginState (s : DeploymentState) (i : DeploymentIntent) : DeploymentState :=
  if preflightReady s i then
    { s with nonceConsumed := true, unsettled := true }
  else
    s

def postExact (e : DeploymentEvidence) : Bool :=
  e.verifierAccepted &&
  e.targetPinned &&
  e.pcrsPinned &&
  e.expectedStateMatched &&
  e.initEnforced

def completionReady (s : DeploymentState) (e : DeploymentEvidence) : Bool :=
  s.nonceConsumed && s.unsettled && postExact e

def completionDecision (s : DeploymentState) (e : DeploymentEvidence) :
    DeploymentDecision :=
  if completionReady s e then .allow else .quarantine

/-- Only an exact completion advances the durable ratchets. -/
def completeState (s : DeploymentState) (i : DeploymentIntent)
    (e : DeploymentEvidence) : DeploymentState :=
  if completionReady s e then
    { sequence := i.sequence
      policyFloor := max s.policyFloor i.policyVersion
      artifactFloor :=
        match i.action with
        | .load => i.artifactGeneration
        | .unload => s.artifactFloor
      artifactLoaded := i.action == .load
      nonceConsumed := true
      unsettled := false }
  else
    s

theorem consumed_nonce_blocks_preflight (s : DeploymentState) (i : DeploymentIntent)
    (h : s.nonceConsumed = true) : preflightReady s i = false := by
  simp [preflightReady, h]

theorem unsettled_target_blocks_preflight (s : DeploymentState) (i : DeploymentIntent)
    (h : s.unsettled = true) : preflightReady s i = false := by
  simp [preflightReady, h]

theorem begin_consumes_nonce (s : DeploymentState) (i : DeploymentIntent)
    (h : preflightReady s i = true) : (beginState s i).nonceConsumed = true := by
  simp [beginState, h]

theorem begin_locks_target (s : DeploymentState) (i : DeploymentIntent)
    (h : preflightReady s i = true) : (beginState s i).unsettled = true := by
  simp [beginState, h]

theorem begin_preserves_floors (s : DeploymentState) (i : DeploymentIntent) :
    (beginState s i).policyFloor = s.policyFloor ∧
    (beginState s i).artifactFloor = s.artifactFloor := by
  by_cases h : preflightReady s i = true <;> simp [beginState, h]

theorem allow_iff_completion_ready (s : DeploymentState) (e : DeploymentEvidence) :
    completionDecision s e = .allow ↔ completionReady s e = true := by
  simp [completionDecision]

theorem allow_requires_exact_attestation (s : DeploymentState)
    (e : DeploymentEvidence) (h : completionDecision s e = .allow) :
    postExact e = true := by
  have ready := (allow_iff_completion_ready s e).mp h
  simp [completionReady] at ready
  exact ready.2

theorem allow_requires_enforced_init (s : DeploymentState)
    (e : DeploymentEvidence) (h : completionDecision s e = .allow) :
    e.initEnforced = true := by
  have exact := allow_requires_exact_attestation s e h
  simp [postExact] at exact
  exact exact.2

theorem failed_completion_keeps_state (s : DeploymentState) (i : DeploymentIntent)
    (e : DeploymentEvidence) (h : postExact e = false) : completeState s i e = s := by
  simp [completeState, completionReady, h]

theorem exact_completion_advances_sequence (s : DeploymentState)
    (i : DeploymentIntent) (e : DeploymentEvidence)
    (pre : preflightReady s i = true) (post : postExact e = true) :
    (completeState (beginState s i) i e).sequence = i.sequence := by
  simp [beginState, pre, completeState, completionReady, post]

theorem exact_completion_does_not_lower_policy_floor (s : DeploymentState)
    (i : DeploymentIntent) (e : DeploymentEvidence)
    (pre : preflightReady s i = true) (post : postExact e = true) :
    s.policyFloor ≤ (completeState (beginState s i) i e).policyFloor := by
  simp [beginState, pre, completeState, completionReady, post]
  exact Nat.le_max_left s.policyFloor i.policyVersion

theorem exact_load_sets_artifact_floor (s : DeploymentState)
    (i : DeploymentIntent) (e : DeploymentEvidence)
    (pre : preflightReady s i = true) (post : postExact e = true)
    (load : i.action = .load) :
    (completeState (beginState s i) i e).artifactFloor = i.artifactGeneration := by
  simp [beginState, pre, completeState, completionReady, post, load]

theorem java_is_mitigation_only :
    assuranceScope .javaAgent = .mitigationOnly := rfl

end SCBE
