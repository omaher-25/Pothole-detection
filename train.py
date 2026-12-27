
import os
import glob
import xml.etree.ElementTree as ET
from pathlib import Path
import yaml

from ultralytics import YOLO

# ---------------------------------
# CONFIGURATION
# ---------------------------------

DATASET = Path("data").resolve()

SPLITS = ["train", "val", "test"]

# ---------------------------------
# STEP 1: FIND ALL CLASSES
# ---------------------------------

classes = set()

for split in SPLITS:
    xml_files = glob.glob(
        str(DATASET / "labels" / split / "*.xml")
    )

    for xml_file in xml_files:
        root = ET.parse(xml_file).getroot()

        for obj in root.findall("object"):
            name = obj.find("name").text.strip()
            classes.add(name)

classes = sorted(classes)

class_map = {
    name: index
    for index, name in enumerate(classes)
}

print("Detected classes:", class_map)

# ---------------------------------
# STEP 2: CONVERT XML TO YOLO TXT
# ---------------------------------

for split in SPLITS:

    label_dir = DATASET / "labels" / split

    for xml_file in label_dir.glob("*.xml"):

        root = ET.parse(xml_file).getroot()

        size = root.find("size")

        img_width = float(size.find("width").text)
        img_height = float(size.find("height").text)

        txt_file = xml_file.with_suffix(".txt")

        annotations = []

        for obj in root.findall("object"):

            class_name = obj.find("name").text.strip()
            class_id = class_map[class_name]

            box = obj.find("bndbox")

            xmin = float(box.find("xmin").text)
            ymin = float(box.find("ymin").text)
            xmax = float(box.find("xmax").text)
            ymax = float(box.find("ymax").text)

            # Normalize coordinates
            x_center = ((xmin + xmax) / 2) / img_width
            y_center = ((ymin + ymax) / 2) / img_height

            width = (xmax - xmin) / img_width
            height = (ymax - ymin) / img_height

            # Clamp coordinates
            x_center = max(0, min(1, x_center))
            y_center = max(0, min(1, y_center))
            width = max(0, min(1, width))
            height = max(0, min(1, height))

            annotations.append(
                f"{class_id} {x_center:.6f} "
                f"{y_center:.6f} {width:.6f} {height:.6f}"
            )

        with open(txt_file, "w") as f:
            f.write("\n".join(annotations))

print("XML to YOLO conversion completed!")

# ---------------------------------
# STEP 3: CREATE DATA.YAML
# ---------------------------------

yaml_data = {
    "path": str(DATASET),
    "train": "images/train",
    "val": "images/val",
    "test": "images/test",
    "nc": len(classes),
    "names": classes
}

yaml_path = DATASET / "data.yaml"

with open(yaml_path, "w") as f:
    yaml.dump(yaml_data, f, sort_keys=False)

print("data.yaml created!")

# ---------------------------------
# STEP 4: TRAIN YOLOV8N ON CPU
# ---------------------------------

model = YOLO("yolov8n.pt")

results = model.train(
    data=str(yaml_path),

    epochs=100,
    imgsz=416,
    batch=4,

    device="cpu",
    workers=2,

    patience=0,
    cache=False,

    optimizer="AdamW",
    lr0=0.001,

    project="runs/detect",
    name="yolov8n_cpu",

    plots=True,
    save=True
)

print("Training completed!")

# ---------------------------------
# STEP 5: VALIDATE MODEL
# ---------------------------------

best_model = YOLO(
    "runs/detect/yolov8n_cpu/weights/best.pt"
)

metrics = best_model.val(
    data=str(yaml_path),
    split="test",
    device="cpu"
)

print("Testing completed!")
print(metrics)
