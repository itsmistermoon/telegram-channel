"""Environment boundary for local fixtures; never inherit Telegram state or credentials."""
import os
from pathlib import Path


def isolated_env(scratch: Path, state: Path, inherited=None):
    scratch, state = scratch.resolve(), state.resolve()
    if state == scratch or not state.is_relative_to(scratch):
        raise ValueError('Fixture state must be inside its scratch directory')
    inherited = os.environ if inherited is None else inherited
    env = {
        key: value for key, value in inherited.items()
        if not key.startswith(('TELEGRAM_', 'OPENCODE_', 'CLAUDE_'))
        and not any(part in key.upper() for part in ('TOKEN', 'SECRET', 'PASSWORD', 'API_KEY'))
    }
    env.update(
        TELEGRAM_STATE_DIR=str(state),
        TELEGRAM_TOPICS_FILE=str(state / 'topics.tsv'),
        TELEGRAM_BOT_TOKEN='123:fake',
    )
    # Resolve symlinks as well as '..' before allowing any child to start.
    for key in ('TELEGRAM_STATE_DIR', 'TELEGRAM_TOPICS_FILE'):
        if not Path(env[key]).resolve().is_relative_to(scratch):
            raise ValueError('Fixture state escapes its scratch directory')
    return env
