"""Event definitions for rawko using bubus."""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field
from bubus import BaseEvent


class AgentState(str, Enum):
    """Agent state machine states."""
    
    IDLE = "idle"
    PLANNING = "planning"
    EVALUATING = "evaluating"
    SYNTHESIZING = "synthesizing"
    PRESENTING = "presenting"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    ERROR = "error"


class LLMProvider(str, Enum):
    """LLM providers."""
    
    CLAUDE = "claude"
    GEMINI = "gemini"
    GPT5 = "gpt5"


# Base Events

class RawkoEvent(BaseEvent):
    """Base event for all rawko events."""
    
    timestamp: datetime = Field(default_factory=datetime.now)
    source: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


# State Machine Events

class StateTransition(RawkoEvent):
    """State machine transition event."""
    
    from_state: AgentState
    to_state: AgentState
    reason: Optional[str] = None


class StateEntered(RawkoEvent):
    """State entered event."""
    
    state: AgentState
    context: Dict[str, Any] = Field(default_factory=dict)


class StateExited(RawkoEvent):
    """State exited event."""
    
    state: AgentState
    duration_ms: Optional[int] = None


# User Interaction Events

class UserInput(RawkoEvent):
    """User provided input."""
    
    content: str
    input_type: str = "text"  # text, command, file_path


class UserCancel(RawkoEvent):
    """User canceled current operation."""
    
    state_at_cancel: AgentState
    reason: str = "ESC key pressed"


class UserApproval(RawkoEvent):
    """User approved the plan."""
    
    plan_id: str
    modifications: Optional[List[str]] = None


class UserRejection(RawkoEvent):
    """User rejected the plan."""
    
    plan_id: str
    reason: Optional[str] = None


# Planning Events

class InsufficientInformation(RawkoEvent):
    """Claude needs more information to create a plan."""
    
    task: str
    missing_info: List[str]
    clarification_prompt: str

class PlanCreated(RawkoEvent):
    """Initial plan created by Claude."""
    
    plan_id: str
    task: str
    plan_content: str
    tools_used: List[str] = Field(default_factory=list)
    context_files: List[str] = Field(default_factory=list)


class PlanEvaluationRequest(RawkoEvent):
    """Request for LLM to evaluate plan."""
    
    plan_id: str
    evaluator: LLMProvider
    plan_content: str


class PlanEvaluationResponse(RawkoEvent):
    """LLM evaluation response."""
    
    plan_id: str
    evaluator: LLMProvider
    feedback: str
    suggestions: List[str] = Field(default_factory=list)
    concerns: List[str] = Field(default_factory=list)
    approval_score: Optional[float] = None  # 0.0 to 1.0


class PlanSynthesisStart(RawkoEvent):
    """Claude begins synthesizing feedback."""
    
    plan_id: str
    evaluations: List[PlanEvaluationResponse]


class PlanSynthesisComplete(RawkoEvent):
    """Claude completed synthesis."""
    
    plan_id: str
    original_plan: str
    refined_plan: str
    changes_made: List[str] = Field(default_factory=list)


# LLM Communication Events

class LLMRequest(RawkoEvent):
    """Request to LLM."""
    
    provider: LLMProvider
    prompt: str
    system_prompt: Optional[str] = None
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    tools: List[str] = Field(default_factory=list)


class LLMResponse(RawkoEvent):
    """Response from LLM."""
    
    provider: LLMProvider
    content: str
    usage: Optional[Dict[str, int]] = None
    finish_reason: Optional[str] = None


class LLMStreamChunk(RawkoEvent):
    """Streaming chunk from LLM."""
    
    provider: LLMProvider
    chunk: str
    is_final: bool = False


class LLMError(RawkoEvent):
    """LLM operation error."""
    
    provider: LLMProvider
    error_type: str
    error_message: str
    retry_after: Optional[int] = None  # seconds


# Indexing Events

class IndexingStart(RawkoEvent):
    """Started indexing codebase."""
    
    path: str
    total_files: Optional[int] = None


class IndexingProgress(RawkoEvent):
    """Indexing progress update."""
    
    files_processed: int
    total_files: int
    current_file: str
    vectors_created: int


class IndexingComplete(RawkoEvent):
    """Indexing completed."""
    
    path: str
    files_indexed: int
    vectors_created: int
    duration_ms: int


class IndexingError(RawkoEvent):
    """Indexing error."""
    
    path: str
    error_type: str
    error_message: str
    file: Optional[str] = None


# UI Events

class UILog(RawkoEvent):
    """Log message for UI."""
    
    level: str  # debug, info, warning, error
    message: str
    details: Optional[Dict[str, Any]] = None


class UIStatusUpdate(RawkoEvent):
    """Status bar update."""
    
    status: str
    progress: Optional[float] = None  # 0.0 to 1.0
    spinner: bool = False


class UIError(RawkoEvent):
    """Error to display in UI."""
    
    title: str
    message: str
    traceback: Optional[str] = None
    recoverable: bool = True


class UIShowPlan(RawkoEvent):
    """Display plan in UI."""
    
    plan_id: str
    plan_content: str
    evaluations: Optional[List[Dict[str, Any]]] = None
    actions: List[str] = Field(default_factory=lambda: ["approve", "reject", "modify"])


# Memory Events

class MemoryStore(RawkoEvent):
    """Store data in memory system."""
    
    key: str
    value: Any
    storage_type: str = "sqlite"  # sqlite, markdown
    persist: bool = True


class MemoryRetrieve(RawkoEvent):
    """Retrieve data from memory."""
    
    key: str
    storage_type: str = "sqlite"
    default: Optional[Any] = None


class MemoryUpdate(RawkoEvent):
    """Update memory entry."""
    
    key: str
    value: Any
    storage_type: str = "sqlite"


# Tool Events

class ToolExecutionStart(RawkoEvent):
    """Tool execution started."""
    
    tool_name: str
    parameters: Dict[str, Any]
    allowed: bool = True


class ToolExecutionComplete(RawkoEvent):
    """Tool execution completed."""
    
    tool_name: str
    result: Any
    duration_ms: int


class ToolExecutionError(RawkoEvent):
    """Tool execution error."""
    
    tool_name: str
    error_type: str
    error_message: str