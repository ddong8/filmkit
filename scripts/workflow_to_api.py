"""UI-format ComfyUI workflow JSON -> API-format(可 /prompt 提交)转换。

通用规则:
- 每个节点 inputs 数组里,link != null 的槽位 -> API inputs[name] = [源节点id, 源slot]
- link == null 且 value != None 的槽位 -> API inputs[name] = value
- value == None 的槽位跳过(用节点默认值;缺必填时按 ComfyUI 报错逐个补)
"""
import json
import sys


def convert(ui_path, api_path):
    w = json.load(open(ui_path, encoding="utf-8"))
    links = {l[0]: (l[1], l[2]) for l in w["links"]}  # link_id -> (from_node, from_slot)
    api = {}
    for n in w["nodes"]:
        if n["type"] == "Note":
            continue
        inputs = {}
        for i in n.get("inputs", []):
            name = i["name"]
            if i.get("link") is not None:
                frm, slot = links[i["link"]]
                inputs[name] = [str(frm), slot]
            elif i.get("value") is not None:
                inputs[name] = i["value"]
        api[str(n["id"])] = {"class_type": n["type"], "inputs": inputs}
    json.dump(api, open(api_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"{len(api)} 个节点 -> {api_path}")
    for nid, node in api.items():
        print(f"  {nid:>4} {node['class_type']}  {node['inputs']}")


if __name__ == "__main__":
    convert(sys.argv[1], sys.argv[2])
