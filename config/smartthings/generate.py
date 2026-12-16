"""Generate v4 capability definitions, translations and presentations for the CLI."""
import json
import sys
from pathlib import Path

from nuckelavee.controls import CONTROLS


def documents(control):
    attr = control.attribute
    schema = dict(type="string", enum=list(control.choices))
    attribute = dict(schema=dict(type="object", properties=dict(value=schema),
                                 required=["value"], additionalProperties=False),
                     setter=control.command)
    args = [dict(name=attr, schema=schema, optional=False)]
    yield "definition", dict(name="Zerowell " + control.name, attributes={attr: attribute},
                             commands={control.command: dict(arguments=args)})
    for index, (tag, label) in enumerate([("ko", control.ko), ("en", control.en)], 1):
        values = {key: dict(label=row[index]) for key, row in control.choices.items()}
        text = dict(label=label, displayTemplate="{{device.label}} {{attribute}} {{value}}",
                    i18n=dict(value=values))
        yield tag, dict(tag=tag, label=label, attributes={attr: text})
    ref = "i18n.attributes." + attr
    label = "{{" + ref + ".label}}"
    alternatives = [dict(key=k, value="{{" + ref + ".i18n.value." + k + ".label}}")
                    for k in control.choices]
    state = dict(value=attr + ".value", valueType="string", alternatives=alternatives)
    command = dict(name=control.command, alternatives=alternatives, argumentType="string")
    if control.toggle:
        detail = dict(label=label, displayType="toggleSwitch", toggleSwitch=dict(
            command=dict(name=control.command, on="on", off="off", argumentType="string"),
            state=dict(value=attr + ".value", on="on", off="off", valueType="string")))
    else:
        detail = dict(label=label, displayType="list", list=dict(state=state, command=command))
    yield "presentation", dict(
        dashboard=dict(states=[dict(label="{{" + attr + ".value}}", alternatives=alternatives)], actions=[]),
        detailView=[detail],
        automation=dict(conditions=[dict(label=label, displayType="list", list=state)],
                        actions=[dict(label=label, displayType="list", list=dict(
                            command=control.command, alternatives=alternatives, argumentType="string"))]))


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    for item in CONTROLS:
        for kind, data in documents(item):
            (output / f"{item.capability}.{kind}.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
