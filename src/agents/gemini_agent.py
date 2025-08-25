"""Gemini agent for planning phase."""
from __future__ import annotations

import json
import os
import uuid
from typing import Any, Dict, List, Optional, Union
from pathlib import Path

from google import genai
from pydantic import BaseModel, Field

from ..core.events import (
    PlanCreated,
    InsufficientInformation,
    LLMRequest,
    LLMResponse,
    LLMError,
    LLMProvider,
    UILog,
)
from ..core.event_bus import event_bus


# Pydantic models for structured responses
class ClarificationNeeded(BaseModel):
    """Response when more information is needed."""
    type: str = "clarification_needed"
    message: str = Field(description="Friendly message asking for specific information")
    missing_info: List[str] = Field(description="List of missing details")


class PlanCreatedResponse(BaseModel):
    """Response when a plan is successfully created."""
    type: str = "plan_created"
    summary: str = Field(description="Brief summary of the plan")
    plan: str = Field(description="Detailed numbered plan with specific steps")
    files_to_modify: List[str] = Field(default_factory=list, description="Files that will be modified")
    files_to_create: List[str] = Field(default_factory=list, description="New files to create")


PlanningResponse = Union[ClarificationNeeded, PlanCreatedResponse]


class GeminiAgent:
    """Gemini agent for planning tasks."""
    
    def __init__(self) -> None:
        """Initialize the Gemini agent."""
        # Initialize client (will be created when needed)
        self.client = None
        self.current_plan_id: Optional[str] = None
        self.current_task: Optional[str] = None
    
    def _ensure_client(self) -> genai.Client:
        """Ensure the client is initialized with proper authentication."""
        if self.client is None:
            # Check for API keys in environment variables
            api_key = (
                os.environ.get('GEMINI_API_KEY') or
                os.environ.get('GOOGLE_API_KEY')
            )
            
            if api_key:
                self.client = genai.Client(api_key=api_key)
            else:
                raise ValueError(
                    "No Gemini API key found. Please set either:\n"
                    "- GEMINI_API_KEY environment variable\n"
                    "- GOOGLE_API_KEY environment variable\n"
                    "\nTo get an API key, visit: https://makersuite.google.com/app/apikey"
                )
        return self.client
    
    async def create_plan(self, task: str, context: Optional[str] = None) -> Optional[str]:
        """Create a plan for the given task using Gemini.
        
        Args:
            task: The task to plan for
            context: Optional context from AGENTS.md or previous attempts
            
        Returns:
            The plan ID if successful, None if more info needed
        """
        self.current_task = task
        
        # Build the prompt
        prompt = self._build_planning_prompt(task, context)
        
        # Emit LLM request event
        await event_bus.emit(LLMRequest(
            provider=LLMProvider.GEMINI,
            prompt=prompt,
            tools=[]
        ))
        
        try:
            # Ensure client is initialized
            client = self._ensure_client()
            
            # Generate response with structured output
            response = client.models.generate_content(
                model="gemini-2.0-flash-exp",
                contents=prompt,
                config={
                    "temperature": 0.7,
                    "max_output_tokens": 2048,
                    "response_mime_type": "application/json",
                    "response_schema": {
                        "type": "object",
                        "properties": {
                            "type": {
                                "type": "string",
                                "enum": ["clarification_needed", "plan_created"]
                            },
                            "message": {
                                "type": "string",
                                "description": "Friendly message or summary"
                            },
                            "missing_info": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "List of missing details"
                            },
                            "summary": {
                                "type": "string",
                                "description": "Brief summary of the plan"
                            },
                            "plan": {
                                "type": "string",
                                "description": "Detailed numbered plan"
                            },
                            "files_to_modify": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Files to modify"
                            },
                            "files_to_create": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Files to create"
                            }
                        },
                        "required": ["type"]
                    }
                }
            )
            
            # Parse the JSON response
            response_data = json.loads(response.text)
            
            if response_data.get('type') == 'clarification_needed':
                # Emit insufficient information event
                await event_bus.emit(InsufficientInformation(
                    task=task,
                    missing_info=response_data.get('missing_info', []),
                    clarification_prompt=response_data.get('message', 'I need more information')
                ))
                
                await event_bus.emit(UILog(
                    level="info",
                    message=f"🤖 Gemini: {response_data.get('message', 'Need clarification')}"
                ))
                
                return None
            
            elif response_data.get('type') == 'plan_created':
                # Generate plan ID
                self.current_plan_id = str(uuid.uuid4())
                
                plan_content = response_data.get('plan', '')
                
                # Emit plan created event
                await event_bus.emit(PlanCreated(
                    plan_id=self.current_plan_id,
                    task=task,
                    plan_content=plan_content,
                    tools_used=[],
                    context_files=response_data.get('files_to_modify', [])
                ))
                
                # Emit the response for display
                await event_bus.emit(LLMResponse(
                    provider=LLMProvider.GEMINI,
                    content=plan_content,
                    finish_reason="stop"
                ))
                
                await event_bus.emit(UILog(
                    level="info",
                    message=f"📋 Plan created: {response_data.get('summary', 'Plan ready')}"
                ))
                
                return self.current_plan_id
                
        except Exception as e:
            await event_bus.emit(LLMError(
                provider=LLMProvider.GEMINI,
                error_type=type(e).__name__,
                error_message=str(e)
            ))
            await event_bus.emit(UILog(
                level="error",
                message=f"Gemini planning error: {str(e)}"
            ))
            raise
    
    def _build_planning_prompt(self, task: str, context: Optional[str] = None) -> str:
        """Build the planning prompt for Gemini."""
        prompt = f"""You are Rawko, an AI planning assistant for a coding agent system.

Analyze this request and determine if you have enough information to create a plan:

USER REQUEST: {task}
"""
        
        if context:
            prompt += f"\nCONTEXT:\n{context}\n"
        
        prompt += """
INSTRUCTIONS:
1. If the request is just a greeting or completely vague, create a ClarificationNeeded response
2. If the request involves reviewing, analyzing, or understanding existing code, that's actionable - create a plan
3. If you can create a concrete plan for the task, create a PlanCreatedResponse

For ClarificationNeeded:
- Set type to "clarification_needed"
- Provide a friendly message asking for specific information
- List what information is missing in missing_info array

For PlanCreatedResponse:
- Set type to "plan_created"
- Provide a brief summary
- Create a detailed, numbered plan with specific steps
- List files that need to be modified or created

Examples of requests needing clarification:
- "Hi" / "Hello" / "Hey"
- "Help me" / "Fix it" 
- "Add a feature" (without specifics)
- "Make it better"
- "What is this?" (without context)

Examples of actionable requests:
- "Review this codebase" / "Analyze the code"
- "What is this project?" (when in a project directory)
- "Add a dark mode toggle to the settings page"
- "Fix the login bug where users can't sign in"
- "Implement user search functionality"
- "Refactor the auth module to use JWT"
- "Explain how this works"
- "Document the API endpoints"

Your response will be parsed as one of the defined response types."""
        
        return prompt


# Global agent instance
gemini_agent = GeminiAgent()