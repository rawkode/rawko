"""Main Textual UI application for rawko."""
from __future__ import annotations

import asyncio
from typing import List, Tuple, Optional

from textual.app import App, ComposeResult
from textual.widgets import Header, Footer, Input, RichLog, Static, ListView, ListItem, Label
from textual.containers import Vertical, Horizontal, ScrollableContainer, VerticalScroll
from textual.binding import Binding
from textual.reactive import reactive
from textual import events

from ..core.event_bus import event_bus
from ..core.state_machine import state_machine
from ..core.events import (
    UserInput,
    UserCancel,
    UserApproval,
    UserRejection,
    UILog,
    UIStatusUpdate,
    LLMStreamChunk,
    PlanCreated,
    StateEntered,
    StateTransition,
    AgentState,
)
from ..agents.claude_agent import claude_agent
from ..agents.gemini_agent import gemini_agent
from .command_palette import CommandPalette, CommandSelected
from .confirmation_dialog import ConfirmationDialog, DialogResult


class RawkoApp(App):
    """Main Textual application for rawko."""
    
    CSS = """
    #input-container {
        height: 3;
        dock: bottom;
    }
    
    #output-log {
        border: none;
        padding: 0 1;
        scrollbar-size: 1 1;
    }
    
    #output-container {
        height: 100%;
        border: none;
    }
    
    #main-content {
        width: 100%;
    }
    
    #right-sidebar {
        width: 25%;
        border-left: solid $primary;
    }
    
    #right-sidebar.hidden {
        display: none;
    }
    
    #right-sidebar.visible {
        display: block;
    }
    
    #todo-container {
        height: 50%;
        padding: 1;
        border-bottom: solid $primary;
    }
    
    #event-container {
        height: 50%;
        padding: 1;
    }
    
    #todo-title {
        text-style: bold;
        color: $primary;
        margin-bottom: 1;
    }
    
    #event-title {
        text-style: bold;
        color: $primary;
        margin-bottom: 1;
    }
    
    #todo-list {
        height: 100%;
    }
    
    #event-log {
        height: 100%;
        scrollbar-size: 1 1;
    }
    
    .todo-item {
        padding: 0 1;
    }
    
    .todo-pending {
        color: $text;
    }
    
    .todo-in-progress {
        color: $warning;
        text-style: bold;
    }
    
    .todo-completed {
        color: $success;
        text-style: dim strike;
    }
    
    Input {
        margin: 0 1;
        border: solid $primary;
    }
    """
    
    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit", priority=True),
        Binding("escape", "cancel", "Cancel", show=True),
    ]
    
    show_event_bus = reactive(False)
    
    def __init__(self):
        """Initialize the app."""
        super().__init__()
        self.current_task: str = ""
        self.current_plan_id: str = ""
        self.awaiting_approval: bool = False
        self.command_palette: Optional[CommandPalette] = None
        self.confirmation_dialog: Optional[ConfirmationDialog] = None
    
    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        # Main horizontal layout
        yield Horizontal(
            # Left side - main content
            Vertical(
                ScrollableContainer(
                    RichLog(id="output-log", highlight=True, markup=True),
                    id="output-container"
                ),
                id="main-content"
            ),
            # Right side - split between todos and events (hidden by default)
            Vertical(
                # Top half - todo list
                Vertical(
                    Static("📋 Agent Tasks", id="todo-title"),
                    ListView(
                        id="todo-list"
                    ),
                    id="todo-container"
                ),
                # Bottom half - event log
                Vertical(
                    Static("🔄 Event Bus", id="event-title"),
                    ScrollableContainer(
                        RichLog(id="event-log", highlight=True, markup=True, max_lines=100),
                        id="event-scroll"
                    ),
                    id="event-container"
                ),
                id="right-sidebar",
                classes="hidden"
            )
        )
        # Bottom input bar
        yield Horizontal(
            Input(placeholder="Enter your task...", id="user-input"),
            id="input-container"
        )
        
        # Command palette (hidden by default)
        self.command_palette = CommandPalette()
        yield self.command_palette
        
        # Confirmation dialog (hidden by default)
        self.confirmation_dialog = ConfirmationDialog()
        yield self.confirmation_dialog
    
    async def on_mount(self) -> None:
        """Initialize the app on mount."""
        # Start the event bus
        await event_bus.start()
        
        # Register event handlers
        self._register_event_handlers()
        
        # Focus the input
        self.query_one("#user-input", Input).focus()
        
        # Log welcome message
        output = self.query_one("#output-log", RichLog)
        output.write("[bold green]Welcome to Rawko![/bold green]")
        output.write("Type your task and press Enter. Press ESC to cancel any operation.")
        output.write("")
        
        # Initialize todo list
        self.update_todo_list([
            ("pending", "Waiting for user input..."),
        ])
    
    def _register_event_handlers(self) -> None:
        """Register handlers for events from the event bus."""
        # Register specific handlers first
        event_bus.subscribe_async(UILog)(self._handle_ui_log)
        event_bus.subscribe_async(UIStatusUpdate)(self._handle_ui_status)
        event_bus.subscribe_async(LLMStreamChunk)(self._handle_llm_stream)
        event_bus.subscribe_async(PlanCreated)(self._handle_plan_created)
        event_bus.subscribe_async(StateEntered)(self._handle_state_entered)
        
        # Import additional event types for logging (bubus doesn't do inheritance)
        from ..core.events import (
            StateExited, PlanSynthesisComplete,
            LLMRequest, LLMResponse
        )
        
        # Register each event type we want to log
        for event_type in [UserInput, UserCancel, StateTransition, StateEntered, 
                          StateExited, UILog, UIStatusUpdate, PlanCreated,
                          PlanSynthesisComplete, LLMRequest, LLMResponse]:
            event_bus.subscribe_async(event_type)(self._log_event)
        
        # Log that we've registered handlers
        output = self.query_one("#output-log", RichLog)
        output.write("[dim]Event handlers registered[/dim]")
    
    async def _handle_ui_log(self, event: UILog) -> None:
        """Handle UI log events."""
        output = self.query_one("#output-log", RichLog)
        
        if event.level == "error":
            output.write(f"[red]❌ {event.message}[/red]")
        elif event.level == "warning":
            output.write(f"[yellow]⚠️  {event.message}[/yellow]")
        elif event.level == "info":
            output.write(f"[cyan]ℹ️  {event.message}[/cyan]")
        else:
            output.write(event.message)
    
    async def _handle_ui_status(self, event: UIStatusUpdate) -> None:
        """Handle status updates."""
        output = self.query_one("#output-log", RichLog)
        output.write(f"[dim]{event.status}[/dim]")
    
    async def _handle_llm_stream(self, event: LLMStreamChunk) -> None:
        """Handle streaming LLM responses."""
        output = self.query_one("#output-log", RichLog)
        # For now, just accumulate - in future could show live streaming
        if event.is_final:
            output.write("")
    
    async def _handle_plan_created(self, event: PlanCreated) -> None:
        """Handle plan creation."""
        self.current_plan_id = event.plan_id
        output = self.query_one("#output-log", RichLog)
        output.write("[bold green]Plan created![/bold green]")
        output.write(event.plan_content)
        output.write("")
    
    async def _handle_state_entered(self, event: StateEntered) -> None:
        """Handle state changes."""
        # Update todo list based on state
        if event.state == AgentState.PLANNING:
            self.update_todo_list([
                ("completed", "Received user input"),
                ("in_progress", "Creating initial plan"),
                ("pending", "Send to Gemini for evaluation"),
                ("pending", "Send to GPT-5 for evaluation"),
                ("pending", "Synthesize feedback"),
                ("pending", "Present final plan"),
            ])
        elif event.state == AgentState.EVALUATING:
            self.update_todo_list([
                ("completed", "Received user input"),
                ("completed", "Created initial plan"),
                ("in_progress", "Evaluating with LLMs"),
                ("pending", "Synthesize feedback"),
                ("pending", "Present final plan"),
            ])
        elif event.state == AgentState.AWAITING_APPROVAL:
            self.awaiting_approval = True
            self.update_todo_list([
                ("completed", "Received user input"),
                ("completed", "Created initial plan"),
                ("completed", "Evaluated with LLMs"),
                ("completed", "Synthesized feedback"),
                ("in_progress", "Awaiting user approval"),
            ])
            # Show the confirmation dialog
            if self.confirmation_dialog:
                self.confirmation_dialog.show(
                    title="Approve Plan?",
                    message="Do you want to execute this plan?"
                )
    
    async def _log_event(self, event) -> None:
        """Log all events to the event bus display."""
        try:
            event_log = self.query_one("#event-log", RichLog)
        except Exception:
            # Widget might not be ready yet
            return
            
        event_type = event.__class__.__name__
        timestamp = event.timestamp.strftime("%H:%M:%S") if hasattr(event, 'timestamp') else ""
        
        # Color code by event type
        if "Error" in event_type:
            color = "red"
        elif "State" in event_type:
            color = "yellow"
        elif "User" in event_type:
            color = "cyan"
        elif "LLM" in event_type or "Plan" in event_type:
            color = "green"
        else:
            color = "dim"
        
        # Format the event
        event_str = f"[{color}]{timestamp} {event_type}[/{color}]"
        
        # Add key details
        if hasattr(event, 'content'):
            event_str += f" - {str(event.content)[:50]}"
        elif hasattr(event, 'message'):
            event_str += f" - {str(event.message)[:50]}"
        elif hasattr(event, 'state'):
            event_str += f" - {event.state}"
        
        event_log.write(event_str)
    
    def update_todo_list(self, todos: List[Tuple[str, str]]) -> None:
        """Update the todo list display.
        
        Args:
            todos: List of (status, description) tuples
                  status can be: pending, in_progress, completed
        """
        todo_list = self.query_one("#todo-list", ListView)
        todo_list.clear()
        
        for status, description in todos:
            # Create styled label based on status
            if status == "completed":
                label = Label(f"✓ {description}", classes="todo-item todo-completed")
            elif status == "in_progress":
                label = Label(f"▶ {description}", classes="todo-item todo-in-progress")
            else:  # pending
                label = Label(f"○ {description}", classes="todo-item todo-pending")
            
            todo_list.append(ListItem(label))
    
    def on_input_changed(self, event: Input.Changed) -> None:
        """Handle input change to detect command trigger."""
        if event.input.id == "user-input" and event.value == ":":
            # Clear the input and show command palette
            event.input.value = ""
            if self.command_palette:
                self.command_palette.show()
    
    async def on_input_submitted(self, event: Input.Submitted) -> None:
        """Handle input submission."""
        input_widget = self.query_one("#user-input", Input)
        output = self.query_one("#output-log", RichLog)
        
        # Get the input text
        text = event.value.strip()
        
        # Check if it's a command palette trigger
        if text == ":":
            input_widget.value = ""
            if self.command_palette:
                self.command_palette.show()
            return
        
        if text:
            self.current_task = text
            output.write(f"[bold cyan]You:[/bold cyan] {text}")
            output.write(f"[dim]Current state: {state_machine.current_state.value}[/dim]")
            
            # Clear the input
            input_widget.value = ""
            
            # Update todo list to show we're starting
            self.update_todo_list([
                ("completed", "Received user input"),
                ("in_progress", "Starting planning..."),
                ("pending", "Create initial plan"),
                ("pending", "Send to LLMs for evaluation"),
                ("pending", "Synthesize feedback"),
                ("pending", "Present final plan"),
            ])
            
            # Test the event bus directly
            output.write("[dim]Testing event bus...[/dim]")
            test_event = UILog(level="info", message="Test event")
            await event_bus.emit(test_event)
            
            # Emit user input event to trigger state machine
            output.write("[dim]Emitting UserInput event...[/dim]")
            try:
                user_event = UserInput(content=text)
                await event_bus.emit(user_event)
                output.write("[dim]UserInput event emitted successfully[/dim]")
            except Exception as e:
                output.write(f"[red]Error emitting UserInput: {e}[/red]")
            
            # Start planning in a background task
            output.write("[dim]Starting planning task...[/dim]")
            try:
                task = asyncio.create_task(self._process_task(text))
                output.write(f"[dim]Task created: {task}[/dim]")
            except Exception as e:
                output.write(f"[red]Error creating task: {e}[/red]")
    
    async def _process_task(self, task: str) -> None:
        """Process a task through the planning pipeline."""
        output = self.query_one("#output-log", RichLog)
        try:
            # First, trigger the state machine to start planning
            output.write(f"[dim]Triggering state machine to PLANNING (current: {state_machine.current_state.value})...[/dim]")
            await state_machine.start_planning(task=task)
            
            output.write("[yellow]⏳ Asking Gemini to analyze your request...[/yellow]")
            
            # Create plan using Gemini
            plan_id = await gemini_agent.create_plan(task)
            
            # Check if plan was created or if more info is needed
            if plan_id is None:
                output.write("[yellow]Gemini needs more information to proceed.[/yellow]")
                # The state machine will handle the transition back to IDLE
                # via the InsufficientInformation event
                return
            
            output.write(f"[dim]Plan created with ID: {plan_id}[/dim]")
            
            # Skip evaluation for now and go straight to presenting
            output.write("[dim]Skipping evaluation, moving to PRESENTING state...[/dim]")
            await state_machine.present_plan()
            output.write(f"[dim]Current state after present_plan: {state_machine.current_state.value}[/dim]")
            
            # Then move to awaiting approval
            output.write("[dim]Moving to AWAITING_APPROVAL state...[/dim]")
            await state_machine.await_approval()
            output.write(f"[dim]Current state after await_approval: {state_machine.current_state.value}[/dim]")
            
        except Exception as e:
            output.write(f"[red]Error in _process_task: {str(e)}[/red]")
            import traceback
            output.write(f"[red]{traceback.format_exc()}[/red]")
    
    def action_cancel(self) -> None:
        """Handle ESC key press."""
        output = self.query_one("#output-log", RichLog)
        output.write("[italic red]Operation cancelled[/italic red]")
        
        # Clear the input
        input_widget = self.query_one("#user-input", Input)
        input_widget.value = ""
        
        # Emit cancel event
        asyncio.create_task(event_bus.emit(UserCancel(
            state_at_cancel=state_machine.current_state
        )))
        
        # Reset todo list
        self.update_todo_list([
            ("pending", "Waiting for user input..."),
        ])
        self.awaiting_approval = False
    
    async def on_dialog_result(self, message: DialogResult) -> None:
        """Handle dialog result."""
        if self.awaiting_approval:
            output = self.query_one("#output-log", RichLog)
            if message.result:
                # User approved
                output.write("[green]✓ Plan approved![/green]")
                await event_bus.emit(UserApproval(
                    plan_id=self.current_plan_id
                ))
            else:
                # User rejected
                output.write("[red]✗ Plan rejected[/red]")
                await event_bus.emit(UserRejection(
                    plan_id=self.current_plan_id,
                    reason="User rejected"
                ))
            self.awaiting_approval = False
    
    def action_show_command_palette(self) -> None:
        """Show the command palette."""
        if self.command_palette:
            self.command_palette.show()
    
    async def on_command_selected(self, message: CommandSelected) -> None:
        """Handle command selection from palette."""
        # Execute the selected command's action
        message.action()
    
    def toggle_event_bus_view(self) -> None:
        """Toggle between chat and event bus views."""
        output = self.query_one("#output-log", RichLog)
        output.write("[dim]Toggling event bus...[/dim]")
        
        self.show_event_bus = not self.show_event_bus
        
        # Get the widgets
        main_content = self.query_one("#main-content", Vertical)
        right_sidebar = self.query_one("#right-sidebar", Vertical)
        
        if self.show_event_bus:
            # Show event bus in right sidebar
            right_sidebar.remove_class("hidden")
            right_sidebar.add_class("visible")
            main_content.styles.width = "75%"
            output.write("[dim]Event bus shown[/dim]")
        else:
            # Hide right sidebar, expand main content
            right_sidebar.remove_class("visible")
            right_sidebar.add_class("hidden")
            main_content.styles.width = "100%"
            output.write("[dim]Event bus hidden[/dim]")
    
    def clear_output_log(self) -> None:
        """Clear the main output log."""
        output = self.query_one("#output-log", RichLog)
        output.clear()
        output.write("[bold green]Welcome to Rawko![/bold green]")
        output.write("Type your task and press Enter. Press ESC to cancel any operation.")
        output.write("")
    
    def show_help(self) -> None:
        """Show help information."""
        output = self.query_one("#output-log", RichLog)
        output.write("[bold cyan]Commands & Shortcuts:[/bold cyan]")
        output.write("  :      - Open command palette (type in input box)")
        output.write("  ESC    - Cancel current operation")
        output.write("  Ctrl+C - Quit application")
        output.write("")
        output.write("[bold cyan]When plan is ready:[/bold cyan]")
        output.write("  A dialog will appear - press Y for Yes, N for No")
        output.write("")
    
    def action_quit(self) -> None:
        """Quit the application."""
        # Stop the event bus
        asyncio.create_task(event_bus.stop())
        self.exit()


def run() -> None:
    """Run the Textual app."""
    app = RawkoApp()
    app.run()


if __name__ == "__main__":
    run()