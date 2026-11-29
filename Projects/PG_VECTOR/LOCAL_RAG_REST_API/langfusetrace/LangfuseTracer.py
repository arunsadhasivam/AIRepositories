# Import the Langfuse client class and the helper that sets user and session ids
from langfuse import Langfuse, propagate_attributes
import os
import logging
logging.basicConfig(level=logging.INFO)

# Simple config: put your keys here (use your own values)
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY")
LANGFUSE_BASE_URL = os.getenv("LANGFUSE_BASE_URL")
os.environ["LANGFUSE_HOST"] = "http://localhost:3000"  # older name, set both to be safe
LLM_MODEL = os.getenv('LLM_MODEL', 'mistral')

# Price in USD per 1 million tokens for each model (edit with your real prices)
MODEL_PRICING = {
    # Example model: input price and output price per 1M tokens
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    # Example model: input price and output price per 1M tokens
    "llama3": {"input": 0.0, "output": 0.0},  # local model, so cost is zero
}

# Why: one class keeps all Langfuse code in one place, so the rest of your app only calls tracer.trace(...)
class LangfuseTracer:

    # Create the client once when the class is created
    def __init__(self):
        # Why: passing keys directly avoids any environment variable problem
        self.langfuse = Langfuse(
            public_key=LANGFUSE_PUBLIC_KEY,  # public key from the config above
            secret_key=LANGFUSE_SECRET_KEY,  # secret key from the config above
            base_url=LANGFUSE_BASE_URL,  # Langfuse server URL
        )

    #check if langfuse is connected and keys are valid
    def langufse_check(self):
        try:
            # Calls the server once to check URL and keys
            self.langfuse.auth_check()
            # Reached only if the call succeeded
            logging.info("Langfuse connected")
            return True
        except Exception as e:
            # Shows the exception type and message, which tells the cause
            logging.error(f"Langfuse failed: {type(e).__name__}: {e}")
            return False    
              
    # Call this method after each LLM call to log it
    def trace(self, name, model, input, output, input_tokens=0, output_tokens=0, user_id=None, session_id=None):
        # Why: propagate_attributes (v4+) applies user and session ids to everything created inside it
        with propagate_attributes(user_id=user_id, session_id=session_id, trace_name=name):
            # Why: in v5 a generation is an observation with as_type="generation"
            with self.langfuse.start_as_current_observation(
                as_type="generation",  # marks this record as an LLM call
                name=name,  # name shown in Langfuse
                model=model,  # model name shown in the trace
                input=input,  # prompt
            ) as gen:
                # Why: output and token usage are known only after the LLM responds
                gen.update(
                    output=output,  # answer text
                    usage_details={"input": input_tokens, "output": output_tokens},  # token counts
                )


    # Calculate cost in USD from token counts and the model price table
    def calculate_cost(self, model, input_tokens, output_tokens):
        # Get the price for this model, default to zero if model is unknown
        price = MODEL_PRICING.get(model, {"input": 0.0, "output": 0.0})
        # Input cost = tokens / 1M * price per 1M
        input_cost = (input_tokens / 1_000_000) * price["input"]
        # Output cost = tokens / 1M * price per 1M
        output_cost = (output_tokens / 1_000_000) * price["output"]
        # Return all three values as a dictionary
        return {"input": input_cost, "output": output_cost, "total": input_cost + output_cost}
    
    # Log an LLM call with token usage and cost (same name and first 7 parameters as before)
    def trace_generation(self, name, model=None, input=None, output=None,
                         input_tokens=0, output_tokens=0, metadata=None,
                         tools=None, tool_calls=None, trace_name=None,
                         error=None, first_token_time=None,
                         cached_tokens=0, reasoning_tokens=0):
        # Tracing must never break the UI
        model = model or LLM_MODEL  # Use the default model if none is provided
        try:
            # Make sure token counts are plain ints, not None
            input_tokens = int(input_tokens or 0)
            output_tokens = int(output_tokens or 0)
            # Calculate cost from the token counts
            cost = self.calculate_cost(model, input_tokens, output_tokens)
            # Print so you can verify what is sent
            logging.info(f"LANGFUSE DEBUG: {model} {input_tokens} {output_tokens} {cost}")
            # Build the usage dict, these fill the Usage columns
            usage = {
                "input": input_tokens,                   # prompt tokens
                "output": output_tokens,                 # completion tokens
                "total": input_tokens + output_tokens,   # total tokens
            }
            # Add cached tokens only if the provider returned them
            if cached_tokens:
                usage["cache_read_input_tokens"] = int(cached_tokens)
            # Add reasoning tokens only if the provider returned them
            if reasoning_tokens:
                usage["reasoning_tokens"] = int(reasoning_tokens)
            # Wrap input with tools only when tools are given, otherwise keep input as it is
            gen_input = {"messages": input, "tools": tools} if tools else input
            # Wrap output with tool calls only when tool calls are given, otherwise keep output as it is
            gen_output = {"role": "assistant", "content": output, "tool_calls": tool_calls} if tool_calls else output
            # Start a generation observation (this is the LLM call record)
            generation = self.langfuse.start_observation(
                name=name,              # Name column
                as_type="generation",   # makes it an LLM generation
                model=model,            # model name, must match for cost
                input=gen_input,        # Input + Available Tools columns
                metadata=metadata,      # Metadata column
            )
            # Build the update fields
            update_args = {
                "output": gen_output,                              # Output + Tool Calls columns
                "usage_details": usage,                            # Usage columns
                "level": "ERROR" if error else "DEFAULT",          # Status column
                "status_message": str(error) if error else None,   # Status Message column
            }
            # Time To First Token only works for streaming calls
            if first_token_time is not None:
                update_args["completion_start_time"] = first_token_time
            # Send cost only if non-zero, otherwise Langfuse calculates it from its own price table
            if cost["total"] > 0:
                update_args["cost_details"] = cost
            # Apply all fields to the generation
            generation.update(**update_args)
            # Set the trace name, this fills the Trace Name column
            if trace_name:
                generation.update_trace(name=trace_name)
            # Close the generation so it is saved
            generation.end()
            # Send immediately
            self.langfuse.flush()
        # Swallow errors so the app keeps running
        except Exception:
            # Print the full error so failures are not hidden
            traceback.print_exc()

    # Call this when the app shuts down
    def flush(self):
        # Send the remaining traces before exit
        self.langfuse.flush()