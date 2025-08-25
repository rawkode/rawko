"""Command palette widget for rawko."""
from __future__ import annotations

from typing import List, Tuple, Optional, Callable
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Input, Static, RichLog
from textual.binding import Binding
from textual.reactive import reactive
from textual.message import Message


class CommandSelected(Message):
    """Message sent when a command is selected."""
    
    def __init__(self, command: str, action: Callable) -> None:
        """Initialize the message."""
        super().__init__()
        self.command = command
        self.action = action
    
    @property
    def control(self):
        """Prevent bubbling."""
        return self


class CommandPalette(Vertical):
    """Command palette widget."""
    
    can_focus = True
    can_focus_children = True
    
    DEFAULT_CSS = """
    CommandPalette {
        layer: modal;
        background: $surface;
        border: thick $primary;
        padding: 1;
        width: 60;
        height: auto;
        max-height: 20;
        margin: 4 8;
        display: none;
    }
    
    CommandPalette.visible {
        display: block;
    }
    
    CommandPalette Input {
        margin-bottom: 1;
    }
    
    CommandPalette .command-list {
        height: auto;
        max-height: 15;
        overflow-y: auto;
    }
    
    CommandPalette .command-item {
        padding: 0 1;
        height: 1;
    }
    
    CommandPalette .command-item.selected {
        background: $primary;
        color: $text;
    }
    """
    
    BINDINGS = [
        Binding("escape", "close", "Close palette", priority=True),
        Binding("up", "previous", "Previous command", priority=True),
        Binding("down", "next", "Next command", priority=True),
        Binding("enter", "select", "Select command", priority=True),
    ]
    
    selected_index = reactive(0)
    visible = reactive(False)
    
    def __init__(self) -> None:
        """Initialize the command palette."""
        super().__init__()
        self.commands: List[Tuple[str, str, Callable]] = []
        self.filtered_commands: List[Tuple[str, str, Callable]] = []
        self._setup_commands()
    
    def _setup_commands(self) -> None:
        """Set up available commands."""
        # Commands will be set up properly when mounted
        self.commands = []
        self.filtered_commands = []
    
    def compose(self) -> ComposeResult:
        """Compose the widget."""
        yield Input(
            placeholder="Type to search commands...",
            id="command-search"
        )
        yield Vertical(id="command-list", classes="command-list")
    
    def on_mount(self) -> None:
        """Handle mount event."""
        # Set up commands that reference the app
        self.commands = [
            ("Toggle Event Bus", "Toggle event bus view", self._toggle_event_bus),
            ("Clear Output", "Clear the output log", self._clear_output),
            ("Show Help", "Show keyboard shortcuts", self._show_help),
        ]
        self.filtered_commands = self.commands.copy()
        self.update_command_list()
    
    def _toggle_event_bus(self) -> None:
        """Toggle event bus through the app."""
        if self.app:
            self.app.toggle_event_bus_view()
    
    def _clear_output(self) -> None:
        """Clear output through the app."""
        if self.app:
            self.app.clear_output_log()
    
    def _show_help(self) -> None:
        """Show help through the app."""
        if self.app:
            self.app.show_help()
    
    def on_input_changed(self, event: Input.Changed) -> None:
        """Handle input change."""
        if event.input.id == "command-search":
            self.filter_commands(event.value)
    
    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Handle Enter key in the search input."""
        if event.input.id == "command-search":
            # Trigger the select action
            self.action_select()
    
    def filter_commands(self, query: str) -> None:
        """Filter commands based on query."""
        query_lower = query.lower()
        if query:
            self.filtered_commands = [
                (name, desc, action)
                for name, desc, action in self.commands
                if query_lower in name.lower() or query_lower in desc.lower()
            ]
        else:
            self.filtered_commands = self.commands.copy()
        
        # Reset selection
        self.selected_index = 0
        self.update_command_list()
    
    def update_command_list(self) -> None:
        """Update the command list display."""
        command_list = self.query_one("#command-list", Vertical)
        command_list.remove_children()
        
        for i, (name, desc, _) in enumerate(self.filtered_commands):
            classes = "command-item selected" if i == self.selected_index else "command-item"
            item = Static(f"{name} - {desc}", classes=classes)
            command_list.mount(item)
    
    def watch_selected_index(self, old: int, new: int) -> None:
        """Watch for selected index changes."""
        if self.is_mounted:
            self.update_command_list()
    
    def action_previous(self) -> None:
        """Select previous command."""
        if self.selected_index > 0:
            self.selected_index -= 1
    
    def action_next(self) -> None:
        """Select next command."""
        if self.selected_index < len(self.filtered_commands) - 1:
            self.selected_index += 1
    
    def action_select(self) -> None:
        """Select the current command."""
        if self.filtered_commands and 0 <= self.selected_index < len(self.filtered_commands):
            name, _, action = self.filtered_commands[self.selected_index]
            # Log for debugging
            if self.app:
                output = self.app.query_one("#output-log")
                output.write(f"[dim]Executing command: {name}[/dim]")
            # Hide first, then execute
            self.hide()
            # Post message to app to execute the command
            self.post_message(CommandSelected(name, action))
    
    def action_close(self) -> None:
        """Close the palette."""
        self.hide()
    
    def show(self) -> None:
        """Show the palette."""
        self.add_class("visible")
        self.visible = True
        
        # Clear and focus the input
        search = self.query_one("#command-search", Input)
        search.value = ""
        search.focus()
        
        # Reset commands
        self.filtered_commands = self.commands.copy()
        self.selected_index = 0
        self.update_command_list()
    
    def hide(self) -> None:
        """Hide the palette."""
        self.remove_class("visible")
        self.visible = False