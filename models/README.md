# Models Folder

Place your trained YOLO model file here.

Expected file:
- `best.pt`

The model file is not included in this repository because it is too large for GitHub. 

You can download or train your own YOLO model and place it here. If you choose to place it in another path, you must update the `YOLO_MODEL_PATH` setting in your `.env` file:

```env
YOLO_MODEL_PATH=models/best.pt
```
