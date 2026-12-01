"""Small stateless helpers shared by Components V2 message renderers."""
import re

from hikari.impl import ContainerComponentBuilder

from utils.constants import WU_GOLD


def gold_container(children):
    return ContainerComponentBuilder(accent_color=WU_GOLD, components=children)


def payload_budget(components):
    """Count nested components and UTF-16 Text Display units in a built payload."""
    count = text = 0
    for component in components:
        count += 1
        if component['type'] == 10:
            text += len(component.get('content', '').encode('utf-16-le')) // 2
        nested_count, nested_text = payload_budget(component.get('components', []))
        count += nested_count
        text += nested_text
        accessory = component.get('accessory')
        if accessory:
            accessory_count, accessory_text = payload_budget([accessory])
            count += accessory_count
            text += accessory_text
    return count, text


def safe(value, limit=100):
    text = str(value or '').replace('@', '＠').replace('<', '‹').replace('>', '›')
    return re.sub(r'([\\`*_~|\[\]()#])', r'\\\1', text.replace('\n', ' ').replace('\r', ' '))[:limit].rstrip('\\')
