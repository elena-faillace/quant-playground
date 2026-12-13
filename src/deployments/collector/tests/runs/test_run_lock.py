"""Tests for the run lock: only one collection pass at a time."""

import pytest
from collector_marketdata.config import LOCK_FILE
from collector_marketdata.runs.run_lock import RunAlreadyInProgress, run_lock


def test_the_lock_file_lives_in_the_locks_folder(tmp_path):
    with run_lock(tmp_path):
        assert (tmp_path / 'meta' / 'locks' / 'collector-lock.lock').exists()
    assert LOCK_FILE.name == 'collector-lock.lock'


def test_a_second_holder_is_refused_and_told_since_when(tmp_path):
    with run_lock(tmp_path):
        with pytest.raises(RunAlreadyInProgress) as refusal:
            with run_lock(tmp_path):
                pass

    assert refusal.value.since.endswith('UTC')


def test_the_lock_is_free_again_after_the_first_holder_is_done(tmp_path):
    with run_lock(tmp_path):
        pass

    with run_lock(tmp_path):
        pass


def test_the_lock_is_released_when_the_pass_raises(tmp_path):
    with pytest.raises(RuntimeError):
        with run_lock(tmp_path):
            raise RuntimeError('the pass broke')

    with run_lock(tmp_path):
        pass
