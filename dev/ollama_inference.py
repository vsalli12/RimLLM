"""Send one generated session prompt to the local Ollama server."""
import argparse
from chronicle_files import PREVIEWS
import json
from pathlib import Path
import requests
from diary_settings import load_settings, selected_model
from ollama_runtime import inference_options, report_speed
from story_memory import MEMORY_PATH, parse_story, save_story


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prompt', type=Path, default=PREVIEWS / 'day1_prompt.json')
    parser.add_argument('--session', type=int, default=0, help='Zero-based session index; never combine reload histories')
    parser.add_argument('--model', help='Ollama model (defaults to the saved selection)')
    parser.add_argument('--memory', type=Path, default=MEMORY_PATH)
    args = parser.parse_args()
    try:
        model = selected_model(args.model)
    except ValueError as error:
        parser.error(str(error))
    data = json.loads(args.prompt.read_text(encoding='utf-8'))
    if not 0 <= args.session < len(data['sessions']):
        parser.error('Session index is out of range')
    settings = load_settings()
    session = data['sessions'][args.session]
    prompt = session['prompt']
    #print(prompt)
    
    print(f"Using session {session['session_id']} ({session['event_count']} events)")
    response = requests.post(
        'http://127.0.0.1:11434/api/chat',
        json={
            'model': model,
            'messages': [
                {'role': 'system', 'content': prompt['system']},
                {'role': 'user', 'content': prompt['user'] if isinstance(prompt['user'], str) else json.dumps(prompt['user'], ensure_ascii=False, indent=2)},
            ],
            'stream': False,
            'think': False,
            'options': inference_options(model, settings['context_tokens'], settings['output_tokens']),
            'format': 'json',
        },
        timeout=600,
    )
    response.raise_for_status()
    payload = response.json()
    report_speed(payload)
    if payload.get('done_reason') == 'length':
        raise ValueError('Token limit reached. Story memory was not changed.')
    content = payload['message']['content']
    print(content)
    try:
        story = parse_story(content, day=data['day'], allow_missing_bits=True)
    except (ValueError, TypeError) as error:
        print(f"Story memory was not changed: {error}")
        return
    save_story(story, session, data['day'], args.memory)
    print(f"Saved chronicle and story_bits to {args.memory}")


if __name__ == '__main__':
    main()
