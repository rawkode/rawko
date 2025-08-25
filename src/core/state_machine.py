"""State machine implementation for rawko using transitions library."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional
from datetime import datetime
from enum import Enum

from transitions import Machine
from transitions.extensions import AsyncMachine
from transitions.extensions.states import add_state_features, Timeout

from .events import (
    AgentState,
    StateTransition,
    StateEntered,
    StateExited,
    UserCancel,
    UserInput,
    UserApproval,
    UserRejection,
    PlanCreated,
    InsufficientInformation,
    PlanSynthesisComplete,
    UILog,
    UIStatusUpdate,
)
from .event_bus import event_bus


# Add timeout features to AsyncMachine
@add_state_features(Timeout)
class TimeoutAsyncMachine(AsyncMachine):
    """Async state machine with timeout support."""
    pass


class RawkoStateMachine:
    """State machine for rawko agent using transitions library."""
    
    # Define states with timeout configurations
    states = [
        {'name': AgentState.IDLE.value},
        {
            'name': AgentState.PLANNING.value,
            'timeout': 60,  # 60 seconds timeout for planning
            'on_timeout': 'timeout_to_idle'
        },
        {
            'name': AgentState.EVALUATING.value,
            'timeout': 30,  # 30 seconds timeout for evaluation
            'on_timeout': 'timeout_to_idle'
        },
        {
            'name': AgentState.SYNTHESIZING.value,
            'timeout': 30,  # 30 seconds timeout for synthesis
            'on_timeout': 'timeout_to_idle'
        },
        {'name': AgentState.PRESENTING.value},
        {'name': AgentState.AWAITING_APPROVAL.value},
        {
            'name': AgentState.EXECUTING.value,
            'timeout': 300,  # 5 minutes timeout for execution
            'on_timeout': 'timeout_to_idle'
        },
        {'name': AgentState.ERROR.value},
    ]
    
    def __init__(self) -> None:
        """Initialize the state machine."""
        self._state_entry_time: Optional[datetime] = None
        self._current_task: Optional[str] = None
        self._current_plan_id: Optional[str] = None
        self._current_plan_content: Optional[str] = None
        
        # Initialize the async state machine
        self.machine = TimeoutAsyncMachine(
            model=self,
            states=self.states,
            initial=AgentState.IDLE.value,
            auto_transitions=False,  # We'll define explicit transitions
            queued=True,  # Queue transitions
            before_state_change='_before_state_change',  # Use string names for async callbacks
            after_state_change='_after_state_change',
            on_exception='_on_exception',
        )
        
        # Define transitions
        self._add_transitions()
        
        # Register event handlers
        self._register_handlers()
    
    def _add_transitions(self) -> None:
        """Add state transitions."""
        # From IDLE
        self.machine.add_transition(
            'start_planning', 
            AgentState.IDLE.value, 
            AgentState.PLANNING.value,
            before=['_store_task'],
            after=['_emit_planning_start']
        )
        
        # From PLANNING
        self.machine.add_transition(
            'evaluate_plan',
            AgentState.PLANNING.value,
            AgentState.EVALUATING.value,
            conditions=['_has_plan'],
            after='_emit_evaluation_start'
        )
        
        # From PLANNING back to IDLE when insufficient information
        self.machine.add_transition(
            'request_info',
            AgentState.PLANNING.value,
            AgentState.IDLE.value,
            after='_emit_info_request'
        )
        
        # Direct path from PLANNING to PRESENTING (skip evaluation)
        self.machine.add_transition(
            'present_plan',
            AgentState.PLANNING.value,
            AgentState.PRESENTING.value,
            after='_emit_present_plan'
        )
        
        # From EVALUATING
        self.machine.add_transition(
            'synthesize_feedback',
            AgentState.EVALUATING.value,
            AgentState.SYNTHESIZING.value,
            after='_emit_synthesis_start'
        )
        
        # From SYNTHESIZING
        self.machine.add_transition(
            'present_plan',
            AgentState.SYNTHESIZING.value,
            AgentState.PRESENTING.value,
            after='_emit_present_plan'
        )
        
        # From PRESENTING
        self.machine.add_transition(
            'await_approval',
            AgentState.PRESENTING.value,
            AgentState.AWAITING_APPROVAL.value
        )
        
        # From AWAITING_APPROVAL
        self.machine.add_transition(
            'execute_plan',
            AgentState.AWAITING_APPROVAL.value,
            AgentState.EXECUTING.value,
            after='_emit_execution_start'
        )
        
        self.machine.add_transition(
            'revise_plan',
            AgentState.AWAITING_APPROVAL.value,
            AgentState.PLANNING.value,
            after='_emit_revision_start'
        )
        
        # From EXECUTING
        self.machine.add_transition(
            'complete_execution',
            AgentState.EXECUTING.value,
            AgentState.IDLE.value,
            after='_emit_execution_complete'
        )
        
        self.machine.add_transition(
            'handle_error',
            AgentState.EXECUTING.value,
            AgentState.IDLE.value,
            after='_emit_error'
        )
        
        # Error transitions (from any state except IDLE)
        for state in [s['name'] for s in self.states if s['name'] != AgentState.IDLE.value]:
            self.machine.add_transition(
                'error',
                state,
                AgentState.ERROR.value,
                after='_emit_error'
            )
        
        # Reset transitions (to IDLE from any state)
        self.machine.add_transition(
            'reset',
            '*',  # From any state
            AgentState.IDLE.value,
            after='_emit_reset'
        )
        
        # Cancel transition (ESC key)
        self.machine.add_transition(
            'cancel',
            '*',  # From any state
            AgentState.IDLE.value,
            after='_emit_cancel'
        )
        
        # Timeout transitions
        self.machine.add_transition(
            'timeout_to_idle',
            '*',
            AgentState.IDLE.value,
            after='_emit_timeout'
        )
    
    def _register_handlers(self) -> None:
        """Register event handlers."""
        # User events
        event_bus.subscribe_async(UserInput)(self._handle_user_input)
        event_bus.subscribe_async(UserCancel)(self._handle_user_cancel)
        event_bus.subscribe_async(UserApproval)(self._handle_user_approval)
        event_bus.subscribe_async(UserRejection)(self._handle_user_rejection)
        
        # Planning events
        event_bus.subscribe_async(PlanCreated)(self._handle_plan_created)
        event_bus.subscribe_async(InsufficientInformation)(self._handle_insufficient_info)
        event_bus.subscribe_async(PlanSynthesisComplete)(self._handle_synthesis_complete)
    
    # State change callbacks
    
    async def _before_state_change(self, **kwargs) -> None:
        """Called before any state change."""
        if hasattr(self, 'state'):
            # Exit current state
            duration_ms = None
            if self._state_entry_time:
                duration_ms = int((datetime.now() - self._state_entry_time).total_seconds() * 1000)
            
            await event_bus.emit(StateExited(
                state=AgentState(self.state),
                duration_ms=duration_ms
            ))
    
    async def _after_state_change(self, **kwargs) -> None:
        """Called after any state change."""
        self._state_entry_time = datetime.now()
        
        await event_bus.emit(StateEntered(
            state=AgentState(self.state),
            context={'task': self._current_task, 'plan_id': self._current_plan_id}
        ))
        
        await event_bus.emit(UIStatusUpdate(
            status=f"State: {self.state}",
            spinner=self.state != AgentState.IDLE.value
        ))
    
    async def _on_exception(self, event_data=None, **kwargs) -> None:
        """Handle exceptions during transitions."""
        error = "Unknown error"
        if event_data and hasattr(event_data, 'error'):
            error = event_data.error
        elif 'error' in kwargs:
            error = kwargs['error']
        
        await event_bus.emit(UILog(
            level="error",
            message=f"State machine error: {str(error)}",
            details={"state": self.state, "error": str(error)}
        ))
        # Don't transition to error state, just log it
    
    # Condition methods
    
    def _has_plan(self) -> bool:
        """Check if a plan exists."""
        return self._current_plan_id is not None
    
    # Action methods
    
    def _store_task(self, **kwargs) -> None:
        """Store the current task."""
        self._current_task = kwargs.get('task', '')
    
    async def _emit_planning_start(self, **kwargs) -> None:
        """Emit planning start event."""
        await event_bus.emit(UILog(
            level="info",
            message=f"Starting to plan: {self._current_task}"
        ))
    
    async def _emit_evaluation_start(self, **kwargs) -> None:
        """Emit evaluation start event."""
        await event_bus.emit(UILog(
            level="info",
            message="Sending plan to LLMs for evaluation"
        ))
    
    async def _emit_synthesis_start(self, **kwargs) -> None:
        """Emit synthesis start event."""
        await event_bus.emit(UILog(
            level="info",
            message="Synthesizing feedback from evaluators"
        ))
    
    async def _emit_present_plan(self, **kwargs) -> None:
        """Emit present plan event."""
        await event_bus.emit(UILog(
            level="info",
            message="Presenting refined plan"
        ))
    
    async def _emit_execution_start(self, **kwargs) -> None:
        """Emit execution start event and actually execute the plan."""
        await event_bus.emit(UILog(
            level="info",
            message="Executing approved plan"
        ))
        
        # Import here to avoid circular dependency
        from ..agents.claude_agent import claude_agent
        
        # Get the current plan
        if self._current_plan_id and self._current_plan_content:
            await event_bus.emit(UILog(
                level="info",
                message="🤖 Claude is now executing the plan..."
            ))
            
            # Execute the plan using Claude
            try:
                await claude_agent.execute_plan(self._current_plan_content)
                # Transition to complete
                await self.complete_execution()
            except Exception as e:
                await event_bus.emit(UILog(
                    level="error",
                    message=f"Execution failed: {str(e)}"
                ))
                await self.handle_error()
    
    async def _emit_execution_complete(self, **kwargs) -> None:
        """Emit execution complete event."""
        await event_bus.emit(UILog(
            level="info",
            message="Execution complete"
        ))
        self._current_task = None
        self._current_plan_id = None
    
    async def _emit_revision_start(self, **kwargs) -> None:
        """Emit revision start event."""
        await event_bus.emit(UILog(
            level="info",
            message="Revising plan based on user feedback"
        ))
    
    async def _emit_error(self, **kwargs) -> None:
        """Emit error event."""
        await event_bus.emit(UILog(
            level="error",
            message="An error occurred"
        ))
    
    async def _emit_reset(self, **kwargs) -> None:
        """Emit reset event."""
        await event_bus.emit(UILog(
            level="info",
            message="State machine reset"
        ))
        self._current_task = None
        self._current_plan_id = None
    
    async def _emit_info_request(self, **kwargs) -> None:
        """Emit info request event."""
        await event_bus.emit(UILog(
            level="info",
            message="Awaiting additional information from user"
        ))
        await event_bus.emit(UIStatusUpdate(
            status="Need more information",
            spinner=False
        ))
    
    async def _emit_cancel(self, **kwargs) -> None:
        """Emit cancel event."""
        await event_bus.emit(UILog(
            level="info",
            message="Operation cancelled"
        ))
        self._current_task = None
        self._current_plan_id = None
    
    async def _emit_timeout(self, **kwargs) -> None:
        """Emit timeout event."""
        await event_bus.emit(UILog(
            level="warning",
            message=f"State {self.state} timed out"
        ))
        self._current_task = None
        self._current_plan_id = None
    
    # Event handlers
    
    async def _handle_user_input(self, event: UserInput) -> None:
        """Handle user input."""
        if self.state == AgentState.IDLE.value:
            await self.start_planning(task=event.content)
    
    async def _handle_user_cancel(self, event: UserCancel) -> None:
        """Handle user cancel."""
        await self.cancel()
    
    async def _handle_user_approval(self, event: UserApproval) -> None:
        """Handle user approval."""
        if self.state == AgentState.AWAITING_APPROVAL.value:
            await self.execute_plan()
    
    async def _handle_user_rejection(self, event: UserRejection) -> None:
        """Handle user rejection."""
        if self.state == AgentState.AWAITING_APPROVAL.value:
            await self.revise_plan()
    
    async def _handle_plan_created(self, event: PlanCreated) -> None:
        """Handle plan creation."""
        self._current_plan_id = event.plan_id
        self._current_plan_content = event.plan_content
        if self.state == AgentState.PLANNING.value:
            await self.evaluate_plan()
    
    async def _handle_insufficient_info(self, event: InsufficientInformation) -> None:
        """Handle insufficient information from planning agent."""
        if self.state == AgentState.PLANNING.value:
            # The clarification message is already displayed by the agent that emitted it
            # No need to duplicate it here
            
            # Clear the current task and plan
            self._current_task = None
            self._current_plan_id = None
            
            # Transition back to IDLE
            await self.request_info()
    
    async def _handle_synthesis_complete(self, event: PlanSynthesisComplete) -> None:
        """Handle synthesis completion."""
        if self.state == AgentState.SYNTHESIZING.value:
            await self.present_plan()
    
    # Public methods
    
    def get_state_diagram(self) -> str:
        """Get a graph representation of the state machine."""
        return self.machine.get_graph().draw(None, format='dot', prog='dot')
    
    @property
    def current_state(self) -> AgentState:
        """Get current state as enum."""
        return AgentState(self.state)
    


# Global state machine instance
state_machine = RawkoStateMachine()