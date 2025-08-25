"""Claude SDK integration for rawko."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any, Dict, List, Optional
from pathlib import Path

from claude_code_sdk import query, ClaudeCodeOptions
from claude_code_sdk.types import (
    AssistantMessage,
    TextBlock,
    ToolUseBlock,
    ToolResultBlock,
    UserMessage,
    SystemMessage,
)

from ..core.events import (
    PlanCreated,
    InsufficientInformation,
    LLMRequest,
    LLMResponse,
    LLMStreamChunk,
    LLMError,
    LLMProvider,
    ToolExecutionStart,
    ToolExecutionComplete,
    UILog,
)
from ..core.event_bus import event_bus


class ClaudeAgent:
    """Claude agent using Claude Code SDK."""
    
    # Read-only tools for planning phase
    PLANNING_TOOLS = ["Read", "Grep", "LS", "Glob"]
    
    # All tools for execution phase
    EXECUTION_TOOLS = ["Read", "Write", "Edit", "MultiEdit", "Bash", "Grep", "LS", "Glob"]

    def __init__(self) -> None:
        """Initialize the Claude agent."""
        self.current_plan_id: Optional[str] = None
        self.conversation_history: List[Dict[str, Any]] = []
        self.current_task: Optional[str] = None

    async def create_plan(self, task: str, context: Optional[str] = None) -> Optional[str]:
        """Create a plan for the given task.

        Args:
            task: The task to plan for
            context: Optional context from AGENTS.md or previous attempts

        Returns:
            The plan ID
        """
        self.current_plan_id = str(uuid.uuid4())

        # Build the prompt
        prompt = self._build_planning_prompt(task, context)

        # Emit LLM request event
        await event_bus.emit(LLMRequest(
            provider=LLMProvider.CLAUDE,
            prompt=prompt,
            tools=self.PLANNING_TOOLS
        ))

        self.current_task = task
        
        # Configure Claude options for planning
        options = ClaudeCodeOptions(
            allowed_tools=self.PLANNING_TOOLS,
            permission_mode='plan',  # Plan mode for read-only exploration
            max_turns=3,  # Allow multiple turns for exploration
            system_prompt="""You are Rawko, an autonomous AI agent that creates detailed plans.

During the PLANNING phase, you must output a structured JSON response.

Your workflow:
1. ASSESS if the user's request has enough information
2. EXPLORE the codebase using Read, Grep, LS, Glob tools (if needed)
3. OUTPUT a JSON response in one of these formats:

Format A - When you need more information:
```json
{
  "type": "clarification_needed",
  "message": "friendly message asking for specific information",
  "missing_info": ["list", "of", "missing", "details"]
}
```

Format B - When you have created a plan:
```json
{
  "type": "plan_created",
  "summary": "brief summary of the plan",
  "plan": "detailed multi-line plan with numbered steps",
  "files_to_modify": ["list", "of", "files"],
  "files_to_create": ["list", "of", "new", "files"]
}
```

Examples:

For "Hi":
```json
{
  "type": "clarification_needed",
  "message": "Hello! What task would you like me to help you with today?",
  "missing_info": ["specific task or feature to implement"]
}
```

For "Add user authentication":
```json
{
  "type": "plan_created",
  "summary": "Implement user authentication system",
  "plan": "1. Create auth module\n2. Add login endpoint\n3. Add JWT tokens\n4. Create middleware\n5. Add tests",
  "files_to_modify": ["src/app.py", "src/routes.py"],
  "files_to_create": ["src/auth.py", "src/middleware/auth.py"]
}
```

IMPORTANT: Your FINAL output must be valid JSON in one of the above formats.
You can explore and use tools first, but end with the JSON response."""
        )

        try:
            plan_content = ""
            tool_uses = []

            # Query Claude
            async for message in query(prompt=prompt, options=options):
                if isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            plan_content += block.text + "\n"
                            # Stream the response
                            await event_bus.emit(LLMStreamChunk(
                                provider=LLMProvider.CLAUDE,
                                chunk=block.text,
                                is_final=False
                            ))
                        elif isinstance(block, ToolUseBlock):
                            tool_uses.append(block.name)
                            await event_bus.emit(ToolExecutionStart(
                                tool_name=block.name,
                                parameters=block.input,
                                allowed=block.name in self.PLANNING_TOOLS
                            ))
                elif isinstance(message, UserMessage):
                    # Handle tool results
                    for block in message.content:
                        if isinstance(block, ToolResultBlock):
                            await event_bus.emit(ToolExecutionComplete(
                                tool_name="tool_result",
                                result=block.content,
                                duration_ms=0
                            ))

            # Try to parse JSON from the response
            import json
            try:
                # Find JSON in the response (it might be wrapped in markdown code blocks)
                json_start = plan_content.find('{"type":')
                if json_start == -1:
                    # Try to find any JSON object
                    json_start = plan_content.rfind('{')
                
                if json_start != -1:
                    json_end = plan_content.rfind('}') + 1
                    json_str = plan_content[json_start:json_end]
                    response_data = json.loads(json_str)
                    
                    if response_data.get('type') == 'clarification_needed':
                        # Emit insufficient information event
                        await event_bus.emit(InsufficientInformation(
                            task=task,
                            missing_info=response_data.get('missing_info', []),
                            clarification_prompt=response_data.get('message', 'I need more information')
                        ))
                        return None
                    
                    elif response_data.get('type') == 'plan_created':
                        # Generate plan ID
                        self.current_plan_id = str(uuid.uuid4())
                        
                        # Emit plan created event
                        await event_bus.emit(PlanCreated(
                            plan_id=self.current_plan_id,
                            task=task,
                            plan_content=response_data.get('plan', ''),
                            tools_used=tool_uses,
                            context_files=response_data.get('files_to_modify', [])
                        ))
                        
                        # Also emit the response for display
                        await event_bus.emit(LLMResponse(
                            provider=LLMProvider.CLAUDE,
                            content=response_data.get('plan', ''),
                            finish_reason="stop"
                        ))
                        
                        return self.current_plan_id
                else:
                    # No JSON found, treat as regular response
                    await event_bus.emit(UILog(
                        level="warning",
                        message="Claude did not provide a structured response"
                    ))
                    
            except json.JSONDecodeError as e:
                await event_bus.emit(UILog(
                    level="error",
                    message=f"Failed to parse Claude's JSON response: {e}"
                ))
            
            # Fallback: emit the raw response
            if plan_content and 'json_str' not in locals():
                await event_bus.emit(LLMResponse(
                    provider=LLMProvider.CLAUDE,
                    content=plan_content,
                    finish_reason="stop"
                ))

            # Store in history
            self.conversation_history.append({
                "role": "user",
                "content": prompt
            })
            self.conversation_history.append({
                "role": "assistant",
                "content": plan_content
            })

            return self.current_plan_id

        except Exception as e:
            await event_bus.emit(LLMError(
                provider=LLMProvider.CLAUDE,
                error_type=type(e).__name__,
                error_message=str(e)
            ))
            raise

    async def synthesize_feedback(
        self,
        plan_id: str,
        original_plan: str,
        evaluations: List[Dict[str, Any]]
    ) -> str:
        """Synthesize feedback from evaluators and refine the plan.

        Args:
            plan_id: The plan ID
            original_plan: The original plan
            evaluations: List of evaluation feedback from other LLMs

        Returns:
            The refined plan
        """
        # Build synthesis prompt
        prompt = self._build_synthesis_prompt(original_plan, evaluations)

        # Query Claude for synthesis
        options = ClaudeCodeOptions(
            allowed_tools=[],  # No tools needed for synthesis
            max_turns=1,
            system_prompt="""You are synthesizing feedback from multiple LLM evaluators.

Your goal is to:
1. Consider all feedback carefully
2. Identify common concerns or suggestions
3. Refine the original plan to address valid points
4. Maintain the plan's clarity and actionability
5. Explain what changes were made and why

Be balanced - not all feedback needs to be incorporated, but explain your reasoning."""
        )

        refined_plan = ""

        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        refined_plan += block.text + "\n"
                        await event_bus.emit(LLMStreamChunk(
                            provider=LLMProvider.CLAUDE,
                            chunk=block.text,
                            is_final=False
                        ))

        return refined_plan

    async def execute_plan(self, plan: str) -> None:
        """Execute an approved plan.

        Args:
            plan: The plan to execute
        """
        prompt = f"""Execute the following plan step by step:

{plan}

Important:
1. Execute each step carefully
2. Verify each step completes successfully before moving to the next
3. Handle any errors gracefully
4. Report progress as you go"""

        options = ClaudeCodeOptions(
            allowed_tools=self.EXECUTION_TOOLS,
            permission_mode='acceptEdits',  # Accept edits during execution
            max_turns=10,  # Allow many turns for complex execution
            system_prompt="You are executing an approved plan. Be thorough and careful."
        )

        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        await event_bus.emit(UILog(
                            level="info",
                            message=block.text
                        ))

    def _build_planning_prompt(self, task: str, context: Optional[str] = None) -> str:
        """Build the planning prompt."""
        prompt = f"Create a detailed plan for the following task:\n\n{task}"

        if context:
            prompt += f"\n\nContext:\n{context}"

        prompt += """

Please:
1. First explore the codebase to understand the current structure
2. Read any relevant files to understand implementation patterns
3. Create a detailed, step-by-step plan
4. Be specific about what needs to be created or modified
5. Consider dependencies and order of operations"""

        return prompt

    def _build_synthesis_prompt(
        self,
        original_plan: str,
        evaluations: List[Dict[str, Any]]
    ) -> str:
        """Build the synthesis prompt."""
        prompt = f"""Original Plan:
{original_plan}

Feedback from evaluators:
"""

        for eval in evaluations:
            prompt += f"\n{eval['evaluator']}:\n"
            prompt += f"Feedback: {eval['feedback']}\n"
            if eval.get('suggestions'):
                prompt += f"Suggestions: {', '.join(eval['suggestions'])}\n"
            if eval.get('concerns'):
                prompt += f"Concerns: {', '.join(eval['concerns'])}\n"
            prompt += "\n"

        prompt += """
Please synthesize this feedback and create a refined plan that:
1. Addresses valid concerns raised
2. Incorporates useful suggestions
3. Maintains clarity and actionability
4. Explains what was changed and why"""

        return prompt


# Global agent instance
claude_agent = ClaudeAgent()