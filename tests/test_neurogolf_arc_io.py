from __future__ import annotations

import json

from neurogolf.arc_io import grid_to_one_hot, load_arc_task, load_labelled_pairs, pad_grid, split_labelled_pairs


def test_labelled_pairs_outside_train_are_loaded_apart_from_the_task(tmp_path):
    task_path = tmp_path / "task002.json"
    task_path.write_text(
        json.dumps(
            {
                "train": [{"input": [[1, 2]], "output": [[2, 1]]}],
                "test": [{"input": [[3, 4]], "output": [[4, 3]]}, {"input": [[9, 9]]}],
                "arc-gen": [
                    {"input": [[5, 6]], "output": [[6, 5]]},
                    {"input": [[1, 2]], "output": [[2, 1]]},  # repeats the train input
                    {"input": [[7, 8]], "output": [[8, 7]]},
                ],
            }
        ),
        encoding="utf-8",
    )

    task = load_arc_task(task_path)
    labelled = load_labelled_pairs(task_path)

    # The task object holds no answer to a pair outside train.
    assert len(task.train) == 1 and len(task.test_inputs) == 2
    # Generated pairs first, then the test entries that carry an output.
    assert [example.input.tolist() for example in labelled] == [[[5, 6]], [[1, 2]], [[7, 8]], [[3, 4]]]

    validation, held_out = split_labelled_pairs(task, labelled, 1)
    assert [grid.tolist() for grid, _ in validation] == [[[5, 6]]]
    # The pair that repeats a train input does not grade anything.
    assert [grid.tolist() for grid, _ in held_out] == [[[7, 8]], [[3, 4]]]

    none, every = split_labelled_pairs(task, labelled, 0)
    assert none == [] and len(every) == 3


def test_load_arc_task_and_static_padding(tmp_path):
    task_path = tmp_path / "task001.json"
    task_path.write_text(
        json.dumps(
            {
                "train": [
                    {"input": [[1, 2], [3, 4]], "output": [[4, 3], [2, 1]]},
                ],
                "test": [{"input": [[0, 1, 2]]}],
            }
        ),
        encoding="utf-8",
    )

    task = load_arc_task(task_path)
    assert task.task_id == "task001"
    assert task.train[0].input.shape == (2, 2)
    assert task.test_inputs[0].shape == (1, 3)

    padded = pad_grid(task.train[0].input, target_size=5)
    assert padded.shape == (5, 5)
    assert padded[0, 0] == 1
    assert padded[4, 4] == 0

    one_hot = grid_to_one_hot(task.train[0].input, target_size=5)
    assert one_hot.shape == (10, 5, 5)
    assert one_hot[1, 0, 0] == 1.0
    assert one_hot[0, 4, 4] == 1.0
