"""Event bus implementation using bubus for rawko."""
from __future__ import annotations

import asyncio
from typing import Any, Optional, Set

from bubus import EventBus as BubusEventBus

from .events import RawkoEvent, UserCancel, StateTransition


class RawkoEventBus:
    """Event bus wrapper for rawko with cancellation support."""
    
    def __init__(self) -> None:
        """Initialize the event bus."""
        self._bus = BubusEventBus()
        self._cancelable_tasks: Set[asyncio.Task] = set()
        self._current_state: Optional[str] = None
        
        # Subscribe to cancel events
        self._bus.on(UserCancel, self._handle_cancel)
    
    async def _handle_cancel(self, event: UserCancel) -> None:
        """Handle user cancel events."""
        # Cancel all cancelable tasks
        for task in self._cancelable_tasks:
            if not task.done():
                task.cancel()
        
        # Clear the set
        self._cancelable_tasks.clear()
        
        # Emit state transition to IDLE
        from .events import AgentState
        if self._current_state and self._current_state != AgentState.IDLE:
            await self.emit(StateTransition(
                from_state=self._current_state,
                to_state=AgentState.IDLE,
                reason="User cancelled operation"
            ))
    
    def subscribe(self, event_type: type[RawkoEvent]) -> Any:
        """Subscribe to events with a decorator."""
        def decorator(handler):
            # Register the handler with bubus
            self._bus.on(event_type, handler)
            return handler
        return decorator
    
    def subscribe_async(self, event_type: type[RawkoEvent]) -> Any:
        """Subscribe to events with async handler."""
        # bubus handles both sync and async automatically
        def decorator(handler):
            # Make sure we register async handlers properly
            self._bus.on(event_type, handler)
            return handler
        return decorator
    
    async def emit(self, event: RawkoEvent) -> Any:
        """Emit an event."""
        # Track state transitions
        if isinstance(event, StateTransition):
            self._current_state = event.to_state
        
        # Dispatch the event
        dispatched = self._bus.dispatch(event)
        
        # Give the event loop a chance to process handlers
        await asyncio.sleep(0)
        
        return None
    
    async def emit_and_wait(self, event: RawkoEvent) -> Any:
        """Emit an event and wait for all handlers."""
        dispatched = self._bus.dispatch(event)
        return await dispatched.event_result()
    
    def add_cancelable_task(self, task: asyncio.Task) -> None:
        """Add a task that should be cancelled on user cancel."""
        self._cancelable_tasks.add(task)
        
        # Remove from set when done
        def remove_task(_):
            self._cancelable_tasks.discard(task)
        
        task.add_done_callback(remove_task)
    
    async def emit_cancelable(self, event: RawkoEvent) -> Any:
        """Emit an event that can be cancelled."""
        # Create a task for the emission
        task = asyncio.create_task(self.emit(event))
        self.add_cancelable_task(task)
        
        try:
            return await task
        except asyncio.CancelledError:
            # Handle cancellation gracefully
            return None
    
    async def start(self) -> None:
        """Start the event bus."""
        # bubus doesn't need explicit start
        pass
    
    async def stop(self) -> None:
        """Stop the event bus."""
        # Cancel all pending tasks
        for task in self._cancelable_tasks:
            if not task.done():
                task.cancel()
        
        # Wait for tasks to complete
        if self._cancelable_tasks:
            await asyncio.gather(*self._cancelable_tasks, return_exceptions=True)
        
        # Stop the event bus
        await self._bus.stop()
    
    def get_history(self, limit: Optional[int] = None) -> list[RawkoEvent]:
        """Get event history."""
        history = self._bus.event_history
        if limit:
            return history[-limit:]
        return history
    
    @property
    def bus(self) -> BubusEventBus:
        """Get the underlying bubus event bus."""
        return self._bus


# Global event bus instance
event_bus = RawkoEventBus()