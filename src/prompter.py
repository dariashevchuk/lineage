import json
from os import path
from pathlib import Path

from openai import OpenAI

from prompting_lib import Prompt

with open('secret', 'r') as f:
    key = f.read()


client = OpenAI(api_key=key)

# initial = Prompt('prompts/initial.json')
# initial.prompt(client)
# initial.save()

# for section_no in tqdm.tqdm(range(1,11)):
#     prompt = Prompt(f'prompts/create{section_no}.json')
#     prompt.prompt(client)
#     prompt.save()
with open('prompts/transform.json','r') as json_file:
            data = json.load(json_file)
            context = data['context']
            task = data['task']
            code = Path('src/SQL_scripts/transformation1.2.sql').read_text()
            sample_input = Path('examples/example.1.1.transformation').read_text()
            sample_output = Path('examples/example.1.1.lineage_adaptation').read_text()
            name = path.basename('src/SQL_scripts/transformation1.2.sql')
            transform_prompt = Prompt(context, task, sample_input, sample_output, code, name)
            transform_prompt.prompt_with_code(client)
            transform_prompt.save_transformed()