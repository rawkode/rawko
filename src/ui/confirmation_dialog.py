"""Simple Yes/No confirmation dialog for rawko."""
from __future__ import annotations

from typing import Optional
from textual.app import ComposeResult
from textual.containers import Vertical, Horizontal
from textual.widgets import Static, Button
from textual.binding import Binding
from textual.message import Message


class DialogResult(Message):
    """Message sent when dialog is closed."""
    
    def __init__(self, result: bool) -> None:
        """Initialize the message."""
        super().__init__()
        self.result = result  # True for Yes, False for No


class ConfirmationDialog(Vertical):
    """Simple confirmation dialog widget."""
    
    DEFAULT_CSS = """
    ConfirmationDialog {
        layer: modal;
        background: $surface;
        border: thick $primary;
        padding: 1;
        width: 50;
        height: 10;
        margin: 8 15;
        display: none;
    }
    
    ConfirmationDialog.visible {
        display: block;
    }
    
    ConfirmationDialog .dialog-title {
        text-style: bold;
        color: $primary;
        margin-bottom: 1;
        text-align: center;
    }
    
    ConfirmationDialog .dialog-message {
        margin-bottom: 2;
        text-align: center;
    }
    
    ConfirmationDialog .button-container {
        height: 3;
        align: center middle;
    }
    
    ConfirmationDialog Button {
        width: 10;
        margin: 0 1;
        color: $text;
        background: $panel;
        border: solid $primary;
    }
    
    ConfirmationDialog .yes-button {
        background: $success;
        color: $text;
    }
    
    ConfirmationDialog .no-button {
        background: $error;
        color: $text;
    }
    """
    
    BINDINGS = [
        Binding("y", "yes", "Yes", priority=True),
        Binding("n", "no", "No", priority=True),
        Binding("escape", "no", "Cancel", priority=True),
    ]
    
    def __init__(self, title: str = "Confirm", message: str = "Are you sure?") -> None:
        """Initialize the dialog."""
        super().__init__()
        self.title = title
        self.message = message
    
    def compose(self) -> ComposeResult:
        """Compose the widget."""
        yield Static(self.title, classes="dialog-title")
        yield Static(self.message, classes="dialog-message")
        yield Horizontal(
            Button("Yes (Y)", variant="success", id="yes-btn", classes="yes-button"),
            Button("No (N)", variant="error", id="no-btn", classes="no-button"),
            classes="button-container"
        )
    
    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button press."""
        if event.button.id == "yes-btn":
            self.action_yes()
        else:
            self.action_no()
    
    def action_yes(self) -> None:
        """Handle Yes action."""
        self.post_message(DialogResult(True))
        self.hide()
    
    def action_no(self) -> None:
        """Handle No action."""
        self.post_message(DialogResult(False))
        self.hide()
    
    def show(self, title: Optional[str] = None, message: Optional[str] = None) -> None:
        """Show the dialog."""
        if title:
            self.query_one(".dialog-title", Static).update(title)
        if message:
            self.query_one(".dialog-message", Static).update(message)
        
        self.add_class("visible")
        
        # Focus the yes button by default
        self.query_one("#yes-btn", Button).focus()
    
    def hide(self) -> None:
        """Hide the dialog."""
        self.remove_class("visible")