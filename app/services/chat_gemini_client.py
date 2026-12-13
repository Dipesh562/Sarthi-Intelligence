import os
from typing import List, Dict, Any, Tuple, Optional
from config import Config
from app.models.chat_session import ChatSession
from app.services.gemini_limiter import call_gemini_with_backoff, QuotaExhaustedError
from app.services.gemini_tool_declarations import get_gemini_tool_declarations

def interpret_turn_with_gemini(
    utterance: str,
    session: ChatSession,
    lang: str = 'hi'
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """
    Calls Gemini Flash to parse a merchant utterance into function calls (0 to 3).
    Privacy by Architecture: No database dumps, inventory, or balances are sent in prompt.
    Returns (tool_calls_list, free_text_reply).
    """
    from google import genai
    from google.genai import types

    gemini_key = getattr(Config, 'GEMINI_API_KEY', None)
    model_name = getattr(Config, 'GEMINI_CHAT_MODEL', None)

    has_cart = bool(session.active_draft_bill_id)
    system_prompt = (
        "You are Chotu, an expert AI kirana store assistant for Indian shopkeepers. "
        "The merchant speaks in Hindi, Marathi, Hinglish, or English. "
        "Your duty is to call the appropriate tools (up to 3 function calls) for store operations. "
        "If the merchant asks general conversational questions or greetings, reply politely in simple Hinglish/Hindi without mentioning numbers. "
        "Never invent, assume, or hallucinate financial numbers or quantities."
    )

    prompt = (
        f"Merchant Utterance: \"{utterance}\"\n"
        f"Context: {{\"has_active_cart\": {str(has_cart).lower()}, \"language\": \"{lang}\"}}"
    )

    tool_config = types.ToolConfig(
        function_calling_config=types.FunctionCallingConfig(mode='AUTO')
    )
    tools = get_gemini_tool_declarations(include_phase2=True)

    config = types.GenerateContentConfig(
        tools=tools,
        tool_config=tool_config,
        system_instruction=system_prompt,
    )

    models_chain = Config.get_model_chain(
        model_name,
        getattr(Config, 'GEMINI_CHAT_FALLBACK_MODELS', None),
    )

    from app.services.llm_orchestrator import run_with_timeout

    timeout_sec = float(getattr(Config, 'LLM_TIMEOUT_SECONDS', 4.0))

    def _execute():
        client = genai.Client(api_key=gemini_key)
        last_err = None
        for m in models_chain:
            try:
                return run_with_timeout(
                    lambda model=m: client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=config
                    ),
                    timeout_seconds=timeout_sec,
                )
            except Exception as e:
                last_err = e
                continue
        if last_err:
            raise last_err

    response = call_gemini_with_backoff(_execute)

    tool_calls = []
    if hasattr(response, 'function_calls') and response.function_calls:
        for fc in response.function_calls:
            params = dict(fc.args) if fc.args else {}
            tool_calls.append({
                "tool": fc.name,
                "params": params
            })

    if tool_calls:
        return tool_calls, None

    # No tools invoked: return conversational text reply
    reply_text = response.text.strip() if hasattr(response, 'text') and response.text else "Ji, main sun raha hoon."
    return [], reply_text
