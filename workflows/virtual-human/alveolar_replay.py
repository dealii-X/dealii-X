"""Pass 4C deformation to the ExaDG preparation stage."""

import csv
import json
import math
import shutil
import zipfile


LOBES = ("4", "5")
DEFAULT_LOBE = "5"


def write_bundle(path, analysis, case, campaign_case, respiratory_period):
    with zipfile.ZipFile(path, "w") as archive:
        for name in ("all_tetra_F.npz", "selection.json"):
            archive.write(analysis / name, name)
        archive.writestr("profile.json", json.dumps({
            "case": case,
            "campaign_case": campaign_case,
            "period_s": respiratory_period,
        }))


def replay_site(bundle, parameters, workdir, output):
    import numpy as np

    lobe = parameters["lobe"]["value"]
    if lobe not in LOBES:
        raise ValueError(f"Choose lobe 4 or 5, got {lobe!r}")
    try:
        element_id = int(parameters["element_id_4C"]["value"])
    except ValueError as error:
        raise ValueError("The 4C element ID must be an integer (0 selects it automatically)") from error

    history = workdir / "all_tetra_F.npz"
    with zipfile.ZipFile(bundle) as archive:
        profile = json.loads(archive.read("profile.json"))
        selection = json.loads(archive.read("selection.json"))
        with archive.open("all_tetra_F.npz") as source, history.open("wb") as target:
            shutil.copyfileobj(source, target)

    with np.load(history) as arrays:
        labels = arrays["labels"]
        default = selection["cells"][lobe]
        selected_id = element_id or default["element_id_4C"]
        if not 1 <= selected_id <= len(labels):
            raise ValueError(f"4C element ID {selected_id} is outside 1–{len(labels)}")
        index = selected_id - 1
        if labels[index] != int(lobe):
            raise ValueError(f"4C element {selected_id} has lobe label {labels[index]}, expected {lobe}")
        nodes = arrays["tetrahedra"][index]
        centre = arrays["X"][nodes].mean(axis=0).tolist()
        cell = {
            **(default if not element_id else {}),
            "element_id_4C": selected_id,
            "centroid_RAS_mm": centre,
            "nodes_4C": (nodes + 1).tolist(),
        }
        selection["cells"] = {lobe: cell}
        times = arrays["times"]
        gradients = arrays["F"][:, index].reshape(len(times), 9)
        determinants = arrays["J"][:, index]
        period = profile["period_s"]
        if not math.isfinite(period) or period <= 0:
            raise ValueError("The recorded respiratory period must be positive")
        columns = ["case", "lobe", "element_id", "X_mm", "Y_mm", "Z_mm", "t_s", "phase_resp"]
        components = [f"F{i}{j}" for i in (1, 2, 3) for j in (1, 2, 3)]
        with (output / "local_F_all_times.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns + components + ["J"])
            for time, gradient, determinant in zip(times, gradients, determinants, strict=True):
                writer.writerow([
                    profile["campaign_case"], lobe, selected_id, *centre,
                    time, (time / period) % 1, *gradient, determinant,
                ])
    (output / "selection.json").write_text(json.dumps(selection, indent=2) + "\n")
    return profile["case"], profile["campaign_case"], lobe, cell
