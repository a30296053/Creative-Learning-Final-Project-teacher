"""出題與 Fact Critic。對外只需要 generate_quiz（出題）與 format_quiz（排版）。"""

from .formatting import format_quiz
from .generator import generate_quiz

__all__ = ["format_quiz", "generate_quiz"]
