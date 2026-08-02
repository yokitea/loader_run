card = "DIAN_CAM_A"
project_prefix = "DIAN"
clip_prefix = project_prefix
print("startswith:", card.startswith(clip_prefix))
print("not startswith:", not card.startswith(clip_prefix))
card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
print("card_folder:", card_folder)
