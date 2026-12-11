"""Load editable generation settings and choose state-based phone numbers."""
from dataclasses import dataclass
from pathlib import Path
from random import Random
import re
import tomllib
import math

try:
    from .generation_logic import reserved_phone
except ImportError:
    from generation_logic import reserved_phone

DEFAULT_SETTINGS = Path(__file__).resolve().parent.parent / 'config' / 'generation.toml'


@dataclass(frozen=True)
class PhoneSettings:
    same_state_probability: float

    def __post_init__(self):
        value = self.same_state_probability
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError('phone.same_state_probability must be a number from 0.0 to 1.0')


def load_phone_settings(path: Path = DEFAULT_SETTINGS) -> PhoneSettings:
    with Path(path).open('rb') as stream:
        settings = tomllib.load(stream)
    if set(settings) - {'generation', 'population', 'phone', 'documents', 'variations'} or not isinstance(settings.get('phone'), dict):
        raise ValueError('Expected a [phone] settings section')
    if set(settings['phone']) != {'same_state_probability'}:
        raise ValueError('Expected phone.same_state_probability; check for missing or misspelled settings')
    return PhoneSettings(**settings['phone'])


def load_generation_settings(path: Path = DEFAULT_SETTINGS) -> dict:
    """Validate the complete probability catalog; this does not render documents."""
    with Path(path).open('rb') as stream:
        settings = tomllib.load(stream)
    load_phone_settings(path)
    generation = settings.get('generation')
    if generation is not None:
        from datetime import date
        if set(generation) != {'entries', 'seed', 'reference_date'}:
            raise ValueError('Expected generation entries, seed, reference_date')
        if type(generation['entries']) is not int or generation['entries'] < 1:
            raise ValueError('generation.entries must be positive')
        if type(generation['seed']) is not int or not -(2**63) <= generation['seed'] < 2**63:
            raise ValueError('generation.seed must be a signed64-bit integer')
        if type(generation['reference_date']) is not date:
            raise ValueError('generation.reference_date must be a TOML date')
    if 'population' in settings:
        try:
            from .population_logic import validate_population
        except ImportError:
            from population_logic import validate_population
        validate_population(settings['population'])
    doc = settings.get('documents', {})
    expected = {'variation_probability', 'variation_seed', 'max_operations_per_document',
                'repeat_policy', 'category_order'}
    if set(doc) != expected:
        raise ValueError('Missing or unknown documents settings')
    def probability(value, label):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f'{label} must be a probability from 0.0 to 1.0')
    probability(doc['variation_probability'], 'documents.variation_probability')
    if type(doc['variation_seed']) is not int:
        raise ValueError('variation_seed must be an integer')
    if type(doc['max_operations_per_document']) is not int or doc['max_operations_per_document'] < 1:
        raise ValueError('max_operations_per_document must be a positive integer')
    if doc['repeat_policy'] not in {'consistent', 'independent'}:
        raise ValueError('Unknown repeat_policy')
    categories = ['formatting', 'context', 'layout', 'corruption', 'scan']
    if not isinstance(doc['category_order'], list) or sorted(doc['category_order']) != sorted(categories):
        raise ValueError('category_order must contain each category exactly once')
    variations = settings.get('variations')
    if not isinstance(variations, dict):
        raise ValueError('Expected variations tables')
    for name, variation in variations.items():
        required = {'category', 'scope', 'fields', 'probability', 'choices', 'weights'}
        if not isinstance(variation, dict) or set(variation) - (required | {'parameters'}) or required - set(variation):
            raise ValueError(f'Invalid keys for variation {name}')
        probability(variation['probability'], name)
        if variation['category'] not in categories or variation['scope'] not in {'occurrence', 'document', 'page'}:
            raise ValueError(f'Invalid category or scope for {name}')
        fields, choices, weights = variation['fields'], variation['choices'], variation['weights']
        if not isinstance(fields, list) or not fields or any(not isinstance(x, str) or not x for x in fields):
            raise ValueError(f'Invalid fields for {name}')
        if not isinstance(choices, list) or not choices or any(not isinstance(x, str) for x in choices) or len(set(choices)) != len(choices):
            raise ValueError(f'Invalid choices for {name}')
        if not isinstance(weights, list) or len(weights) != len(choices) or any(
            type(w) not in (int, float) or not math.isfinite(w) or w < 0 for w in weights
        ) or not math.isfinite(sum(weights)) or sum(weights) <= 0:
            raise ValueError(f'Invalid choice weights for {name}')
        if not isinstance(variation.get('parameters', {}), dict):
            raise ValueError(f'Invalid parameters for {name}')
    return settings


def plan_document_variations(settings: dict, occurrences: list[dict], rng: Random,
                             page_count: int = 1) -> list[dict]:
    """Sample an explicit recipe. Occurrences require unique id and field keys.

    Returned actions are plans, not applied changes. A renderer must reject
    unsupported actions, check applicability and parameters, and regenerate
    annotations after applying the supported recipe.
    """
    doc = settings['documents']
    if type(page_count) is not int or page_count < 1:
        raise ValueError('page_count must be positive')
    if len({o['id'] for o in occurrences}) != len(occurrences):
        raise ValueError('Occurrence IDs must be unique')
    if rng.random() >= doc['variation_probability']:
        return []
    result = []
    cache = {}
    ordered = sorted(settings['variations'].items(),
                     key=lambda item: doc['category_order'].index(item[1]['category']))
    for name, operation in ordered:
        matching = [o for o in occurrences if '*' in operation['fields'] or o['field'] in operation['fields']]
        if not matching:
            continue
        targets = matching if operation['scope'] == 'occurrence' else (
            [{'id': 'document', 'field': '*'}] if operation['scope'] == 'document' else
            [{'id': f'page:{page}', 'field': '*'} for page in range(1, page_count + 1)])
        for target in targets:
            key = (name, target['field'])
            reuse = doc['repeat_policy'] == 'consistent' and operation['scope'] == 'occurrence'
            if reuse and key in cache:
                selected = cache[key]
            else:
                selected = (rng.choices(operation['choices'], operation['weights'], k=1)[0]
                            if rng.random() < operation['probability'] else None)
                if reuse:
                    cache[key] = selected
            if selected is not None:
                result.append({'operation': name, 'category': operation['category'],
                               'scope': operation['scope'], 'target': target['id'],
                               'fields': operation['fields'], 'choice': selected,
                               'parameters': operation.get('parameters', {})})
    limit = doc['max_operations_per_document']
    if len(result) > limit:
        if doc['repeat_policy'] == 'consistent':
            raise ValueError('Variation plan exceeds operation cap; increase it to preserve repeated-field consistency')
        selected_indices = sorted(rng.sample(range(len(result)), limit))
        result = [result[i] for i in selected_indices]
    return result


def generate_phone_for_state(state: str, area_codes_by_state: dict[str, list[str]],
                             rng: Random, settings: PhoneSettings) -> dict:
    """Choose a code uniformly within the drawn same/different-state pool.

    Use the included database lookup as input. Save returned metadata and the
    loaded settings with the batch. Missing eligible pools fail before drawing;
    they never silently change the configured odds.
    """
    if state in {'OR', 'WV'} or state not in area_codes_by_state:
        raise ValueError('Person state is excluded or missing from the area-code lookup')
    codes = {}
    for region, values in sorted(area_codes_by_state.items()):
        if region in {'OR', 'WV'}:
            continue
        for code in sorted(set(values)):
            if not isinstance(code, str) or not re.fullmatch(r'[2-9][0-9]{2}', code):
                raise ValueError('Area codes must contain three canonical ASCII digits')
            if code in codes and codes[code] != region:
                raise ValueError('An area code cannot belong to multiple states in this lookup')
            codes[code] = region
    same = sorted(code for code, region in codes.items() if region == state)
    other = sorted(code for code, region in codes.items() if region != state)
    probability = settings.same_state_probability
    if (probability > 0 and not same) or (probability < 1 and not other):
        raise ValueError('Area-code lookup cannot satisfy the configured probability')
    matches = rng.random() < probability
    code = rng.choice(same if matches else other)
    return {'full_phone_number': reserved_phone(code, rng=rng),
            'area_code': code, 'area_code_state': codes[code],
            'same_state': matches}
