import os
import json
import aiohttp
from aiogram import Router, F
from aiogram.types import Message, MessageEntity
from aiogram.filters import Command
from dotenv import load_dotenv
from prompt import get_prompt, load_prompts  # Import both functions

# Load environment variables
load_dotenv()

# Create a router for our translation commands
translate_router = Router()

# Get Gemini API key from environment variables
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AIzaSyA9iTllk8oT-wLGVrA6G7JZ_gbyL-gczQc")
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"

# Helper function to convert entities to HTML tags
def text_with_entities_to_html(text, entities):
    if not entities:
        return text
    
    # Sort entities by offset
    sorted_entities = sorted(entities, key=lambda e: e.offset)
    
    # Create a list of characters from the original text
    result = list(text)
    
    # Insert HTML tags at appropriate positions
    # We process entities from right to left to avoid offset issues
    for entity in reversed(sorted_entities):
        start = entity.offset
        end = entity.offset + entity.length
        
        # Determine the HTML tags based on entity type
        if entity.type == "bold":
            open_tag, close_tag = "<b>", "</b>"
        elif entity.type == "italic":
            open_tag, close_tag = "<i>", "</i>"
        elif entity.type == "underline":
            open_tag, close_tag = "<u>", "</u>"
        elif entity.type == "strikethrough":
            open_tag, close_tag = "<s>", "</s>"
        elif entity.type == "code":
            open_tag, close_tag = "<code>", "</code>"
        elif entity.type == "pre":
            open_tag, close_tag = "<pre>", "</pre>"
        elif entity.type == "text_link" and hasattr(entity, "url"):
            open_tag = f'<a href="{entity.url}">'
            close_tag = "</a>"
        elif entity.type == "mention":
            # Keep mentions as is
            continue
        elif entity.type == "url":
            # URLs are automatically formatted in HTML
            continue
        else:
            # Skip unsupported entity types
            continue
        
        # Insert tags
        result.insert(end, close_tag)
        result.insert(start, open_tag)
    
    # Join the list back into a string
    return "".join(result)

async def translate_text(text: str, prompt_index=None, parse_mode=None, entities=None, max_retries=3) -> tuple:
    """Translate English text to Hindi using Gemini API
    Returns a tuple of (translated_text, parse_mode)
    """
    retries = 0
    last_error = None
    
    while retries < max_retries:
        try:
            # Convert text with entities to HTML if entities are provided
            html_text = text
            if entities:
                html_text = text_with_entities_to_html(text, entities)
                # Always use HTML parse mode when entities are present
                parse_mode = "HTML"
            
            # Load all prompts
            prompts = load_prompts()
            
            # Build the complete prompt using all guidelines
            if prompt_index is not None and prompts and 0 <= prompt_index < len(prompts):
                # If a specific prompt index is provided, use only that prompt
                prompt = prompts[prompt_index]
            else:
                # Otherwise, combine all prompts
                prompt = "\n".join(prompts)
            
            # Add instructions to preserve HTML formatting
            if entities:
                prompt += "\n\nIMPORTANT: This text contains HTML formatting tags. Please preserve ALL HTML tags (<b>, <i>, <a>, etc.) exactly as they appear in the original text. Only translate the text content, not the HTML tags.\n"
            
            # Add the text to translate
            prompt += f"\n\nText to translate: {html_text}\n"
            
            payload = {
                "contents": [{
                    "parts": [{
                        "text": prompt
                    }]
                }]
            }
            
            # Make the API request
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{GEMINI_API_URL}?key={GEMINI_API_KEY}",
                    json=payload,
                    headers={"Content-Type": "application/json"}
                ) as response:
                    if response.status == 200:
                        result = await response.json()
                        # Extract the translated text from the response
                        if result.get("candidates") and len(result["candidates"]) > 0:
                            translated_text = result["candidates"][0]["content"]["parts"][0]["text"]
                            
                            # Clean up the response to get just the translation
                            cleaned_text = translated_text.strip()
                            
                            # Remove common prefixes that might still appear
                            prefixes_to_remove = [
                                "Here's the translation:", 
                                "Translation:", 
                                "Hindi translation:",
                                "Translated text:",
                                "Here is the Hindi translation:",
                                "In Hindi:",
                                "Hindi:"
                            ]
                            
                            for prefix in prefixes_to_remove:
                                if cleaned_text.lower().startswith(prefix.lower()):
                                    cleaned_text = cleaned_text[len(prefix):].strip()
                            
                            # Return the cleaned text and the original parse mode (or HTML as fallback)
                            return cleaned_text, parse_mode or "HTML"
                    else:
                        last_error = f"Translation failed: API returned status {response.status}"
                        logger.warning(f"Translation attempt {retries+1} failed: {last_error}")
        except Exception as e:
            last_error = f"Translation failed: {str(e)}"
            logger.warning(f"Translation attempt {retries+1} failed: {last_error}")
        
        # Increment retry counter
        retries += 1
        
        # Wait before retrying (exponential backoff)
        if retries < max_retries:
            await asyncio.sleep(2 ** retries)  # 2, 4, 8 seconds between retries
    
    # If we get here, all retries failed
    return last_error, None

@translate_router.message(Command("tr"))
async def translate_command(message: Message):
    """Handle the /tr command to translate a replied message"""
    # Check if the command is replying to a message
    if not message.reply_to_message:
        await message.reply("Please reply to a message you want to translate.")
        return
    
    # Get the text from the replied message
    original_text = message.reply_to_message.text
    if not original_text:
        await message.reply("The replied message doesn't contain any text to translate.")
        return
    
    # Check if a prompt index is specified (e.g., /tr 2)
    prompt_index = None  # Default to using all prompts
    command_parts = message.text.split()
    if len(command_parts) > 1 and command_parts[1].isdigit():
        prompt_index = int(command_parts[1]) - 1  # Convert to 0-based index
    
    # Get the parse mode from the original message if available
    parse_mode = "HTML"  # Always use HTML for formatting
    
    # Translate the text using the specified prompt or all prompts
    # Pass the entities to preserve formatting
    translated_text, returned_parse_mode = await translate_text(
        original_text, 
        prompt_index, 
        parse_mode,
        entities=message.reply_to_message.entities
    )
    
    # Reply with just the translated text using the returned parse mode
    await message.reply(translated_text, parse_mode=returned_parse_mode)

# Register any other translation-related commands here
