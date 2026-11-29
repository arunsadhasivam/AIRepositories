# Import the Langfuse client class and the helper that sets user and session ids
from langfuse import Langfuse, propagate_attributes
import traceback
# Import os to read environment variables
import os
# Import logging to print errors
import logging
# Show INFO level logs and above
logging.basicConfig(level=logging.INFO)

# Read the public key from the environment
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY")
# Read the secret key from the environment
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY")
# Read the Langfuse server URL from the environment
LANGFUSE_BASE_URL = os.getenv("LANGFUSE_BASE_URL")
# Older name of the server URL setting, set to be safe
os.environ["LANGFUSE_HOST"] = "http://localhost:3000"
LLM_MODEL = os.getenv('LLM_MODEL', 'mistral')

# Price in USD per 1 million tokens for each model (edit with your real prices)
MODEL_PRICING = {
    # Example model: input price and output price per 1M tokens
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    # Example model: input price and output price per 1M tokens
    "llama3": {"input": 0.0, "output": 0.0},  # local model, so cost is zero
}


# One class keeps all Langfuse code in one place
class LangfuseTracer:

    # Create the client once when the class is created
    def __init__(self):
        # Create the Langfuse client with keys and server URL
        self.langfuse = Langfuse(
            public_key=LANGFUSE_PUBLIC_KEY,  # public key
            secret_key=LANGFUSE_SECRET_KEY,  # secret key
            base_url=LANGFUSE_BASE_URL,      # Langfuse server URL
        )

    def calculate_cost(self, model, input_tokens, output_tokens):
        # Get the price for this model
        price = MODEL_PRICING.get(model)
        # Warn if the model is missing, otherwise cost is silently zero
        if price is None:
            # Show the exact model name that failed to match
            logging.warning(f"No pricing found for model '{model}'")
            # Fall back to zero price
            price = {"input": 0.0, "output": 0.0}
        # Input cost = tokens / 1M * price per 1M
        input_cost = (input_tokens / 1_000_000) * price["input"]
        # Output cost = tokens / 1M * price per 1M
        output_cost = (output_tokens / 1_000_000) * price["output"]
        # Return all three values as a dictionary
        return {"input": input_cost, "output": output_cost, "total": input_cost + output_cost}

    # Log non LLM events like UI_RESPONSE_TIME and INFERENCE_TIME (events cannot hold cost)
    def trace_event(self, name, input=None, output=None, metadata=None):
        # Tracing must never break the UI
        try:
            # Create the event in Langfuse
            self.langfuse.create_event(
                name=name,          # event name
                input=input,        # shows in Input
                output=output,      # shows in Output
                metadata=metadata,  # extra info
            )
            # Send immediately
            self.langfuse.flush()
        # Swallow errors so the app keeps running
        except Exception as e:
            # Log the cause of the failure
            logging.error(f"Langfuse trace failed: {type(e).__name__}: {e}")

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