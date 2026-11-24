"""Built-in coding problems, for when Gemini (and Groq) can't write one: the interview still gets its coding round.
Same fields as ai.generate_coding_problem's; mock.coding_question turns one into a question row."""
import random


def _p(title, difficulty, skill, statement, examples, constraints, spoken, solution, complexity, key_points):
    return {"title": title, "difficulty": difficulty, "skill": skill, "language": "Python (or a language you prefer)",
            "statement": statement, "examples": [{"input": i, "output": o, "explanation": e} for i, o, e in examples],
            "constraints": constraints, "spoken_intro": spoken, "reference_solution": solution, "complexity": complexity,
            "key_points": key_points,
            "good_answer_signals": ["states the approach before coding", "handles the edge cases",
                                    "gives the time and space complexity", "tests with an example"]}


BANK = [
    _p("First Unique Character", "easy", "hash maps",
       "Write first_unique(s: str) -> int that returns the index of the first character in s that appears exactly "
       "once, or -1 if there is none.",
       [("s = \"leetcode\"", "0", "'l' appears once"), ("s = \"aabb\"", "-1", "every character repeats")],
       ["0 <= len(s) <= 100,000", "lowercase English letters"],
       "Find the first character in a string that appears only once. The full problem is on the screen; talk me "
       "through your approach as you write it.",
       "from collections import Counter\n\ndef first_unique(s):\n    counts = Counter(s)          # one pass to count\n"
       "    for i, ch in enumerate(s):   # second pass: first with count 1\n        if counts[ch] == 1:\n"
       "            return i\n    return -1",
       "O(n) time, O(1) space (26 letters)",
       ["count first, then scan in order", "empty string returns -1", "linear time, not nested loops"]),
    _p("Balanced Brackets", "easy", "stacks",
       "Write is_balanced(s: str) -> bool that says whether every bracket in s, (), [] and {}, is closed in the right "
       "order. Other characters are ignored.",
       [("s = \"a(b[c]{d})\"", "True", ""), ("s = \"(]\"", "False", "wrong closing bracket"), ("s = \"((\"", "False", "never closed")],
       ["0 <= len(s) <= 100,000"],
       "Check whether the brackets in a string are balanced. The problem is on the screen; explain your thinking as you go.",
       "def is_balanced(s):\n    pairs = {')': '(', ']': '[', '}': '{'}\n    stack = []\n    for ch in s:\n"
       "        if ch in '([{':\n            stack.append(ch)\n        elif ch in pairs:\n"
       "            if not stack or stack.pop() != pairs[ch]:\n                return False\n    return not stack",
       "O(n) time, O(n) space",
       ["a stack of open brackets", "a closing bracket with an empty stack is invalid", "leftover open brackets are invalid"]),
    _p("Merge Two Sorted Lists", "easy", "two pointers",
       "Write merge_sorted(a: list[int], b: list[int]) -> list[int] that merges two sorted lists into one sorted list "
       "without calling sort.",
       [("a = [1, 4, 7], b = [2, 3, 9]", "[1, 2, 3, 4, 7, 9]", ""), ("a = [], b = [5]", "[5]", "")],
       ["0 <= len(a), len(b) <= 100,000", "both inputs are sorted ascending"],
       "Merge two sorted lists into one, without using a sort. The details are on the screen; walk me through it.",
       "def merge_sorted(a, b):\n    i = j = 0\n    out = []\n    while i < len(a) and j < len(b):\n"
       "        if a[i] <= b[j]:\n            out.append(a[i]); i += 1\n        else:\n            out.append(b[j]); j += 1\n"
       "    return out + a[i:] + b[j:]   # whatever is left",
       "O(n + m) time, O(n + m) space",
       ["two pointers", "append the remainder of the longer list", "stable with equal values"]),
    _p("Merge Overlapping Intervals", "medium", "sorting",
       "Write merge_intervals(intervals: list[list[int]]) -> list[list[int]] that merges every overlapping pair of "
       "[start, end] intervals and returns the result sorted by start.",
       [("[[1,3],[2,6],[8,10]]", "[[1,6],[8,10]]", "[1,3] and [2,6] overlap"), ("[[1,4],[4,5]]", "[[1,5]]", "touching counts as overlapping")],
       ["0 <= len(intervals) <= 100,000", "start <= end"],
       "Merge overlapping time intervals. The full problem is on the screen; tell me your approach as you code it.",
       "def merge_intervals(intervals):\n    out = []\n    for start, end in sorted(intervals):\n"
       "        if out and start <= out[-1][1]:\n            out[-1][1] = max(out[-1][1], end)   # extend the last one\n"
       "        else:\n            out.append([start, end])\n    return out",
       "O(n log n) time for the sort, O(n) space",
       ["sort by start first", "compare with the last merged interval", "take the max end (nested intervals)"]),
    _p("Longest Substring Without Repeats", "medium", "sliding window",
       "Write longest_unique(s: str) -> int that returns the length of the longest substring of s with no repeated "
       "characters.",
       [("s = \"abcabcbb\"", "3", "\"abc\""), ("s = \"pwwkew\"", "3", "\"wke\""), ("s = \"\"", "0", "")],
       ["0 <= len(s) <= 100,000"],
       "Find the longest stretch of a string with no repeated characters. The details are on the screen; talk me through it.",
       "def longest_unique(s):\n    last = {}          # character -> last index seen\n    start = best = 0\n"
       "    for i, ch in enumerate(s):\n        if last.get(ch, -1) >= start:\n            start = last[ch] + 1   # move past the repeat\n"
       "        last[ch] = i\n        best = max(best, i - start + 1)\n    return best",
       "O(n) time, O(k) space for the characters seen",
       ["sliding window with a start pointer", "jump start past the previous occurrence", "only move start forward"]),
    _p("Top K Frequent Words", "medium", "hash maps and heaps",
       "Write top_k(words: list[str], k: int) -> list[str] that returns the k most frequent words, most frequent "
       "first; ties go in alphabetical order.",
       [("words = [\"a\",\"b\",\"a\",\"c\",\"b\",\"a\"], k = 2", "[\"a\", \"b\"]", ""),
        ("words = [\"x\",\"y\"], k = 1", "[\"x\"]", "a tie: alphabetical")],
       ["1 <= k <= number of distinct words", "len(words) <= 100,000"],
       "Return the most frequent words in a list. The full problem is on the screen; explain how you handle ties.",
       "from collections import Counter\nimport heapq\n\ndef top_k(words, k):\n    counts = Counter(words)\n"
       "    return heapq.nsmallest(k, counts, key=lambda w: (-counts[w], w))",
       "O(n + d log k) time, O(d) space for d distinct words",
       ["count with a hash map", "a heap or sort with (-count, word)", "the tie-break order"]),
    _p("LRU Cache", "hard", "data structure design",
       "Implement class LRUCache with __init__(capacity: int), get(key) -> value or -1, and put(key, value). When "
       "full, put removes the least recently used key. get and put must both be O(1).",
       [("cache = LRUCache(2); put(1,1); put(2,2); get(1); put(3,3); get(2)", "get(1) = 1, get(2) = -1",
         "2 was the least recently used when 3 came in")],
       ["1 <= capacity <= 10,000", "up to 100,000 calls"],
       "Design a least-recently-used cache with constant-time get and put. The details are on the screen; talk me "
       "through your design first.",
       "from collections import OrderedDict\n\nclass LRUCache:\n    def __init__(self, capacity):\n"
       "        self.cap, self.d = capacity, OrderedDict()\n    def get(self, key):\n        if key not in self.d:\n"
       "            return -1\n        self.d.move_to_end(key)          # now the most recent\n        return self.d[key]\n"
       "    def put(self, key, value):\n        self.d[key] = value\n        self.d.move_to_end(key)\n"
       "        if len(self.d) > self.cap:\n            self.d.popitem(last=False)  # the least recent",
       "O(1) per call, O(capacity) space",
       ["hash map plus a doubly linked list (or OrderedDict)", "get also counts as a use", "evict only when over capacity"]),
    _p("Sliding Window Maximum", "hard", "deques",
       "Write window_max(nums: list[int], k: int) -> list[int] that returns the maximum of every window of k "
       "consecutive numbers, in order, in O(n) time.",
       [("nums = [1,3,-1,-3,5,3,6,7], k = 3", "[3,3,5,5,6,7]", "")],
       ["1 <= k <= len(nums) <= 100,000"],
       "Find the maximum of every window of k numbers in linear time. The problem is on the screen; explain your idea first.",
       "from collections import deque\n\ndef window_max(nums, k):\n    dq, out = deque(), []   # indexes, values decreasing\n"
       "    for i, x in enumerate(nums):\n        while dq and nums[dq[-1]] <= x:\n            dq.pop()\n        dq.append(i)\n"
       "        if dq[0] <= i - k:\n            dq.popleft()        # left the window\n        if i >= k - 1:\n"
       "            out.append(nums[dq[0]])\n    return out",
       "O(n) time, O(k) space",
       ["a monotonic deque of indexes", "drop indexes that left the window", "why it's O(n): each index in and out once"]),
    _p("Word Ladder Length", "hard", "graphs and BFS",
       "Write ladder_length(begin: str, end: str, words: list[str]) -> int: the number of words in the shortest chain "
       "from begin to end where each step changes one letter and every word after begin is in words. 0 if impossible.",
       [("begin = \"hit\", end = \"cog\", words = [\"hot\",\"dot\",\"dog\",\"lot\",\"log\",\"cog\"]", "5",
         "hit -> hot -> dot -> dog -> cog"), ("same, without \"cog\"", "0", "")],
       ["all words have the same length", "len(words) <= 5,000"],
       "Find the shortest chain of one-letter changes between two words. The details are on the screen; talk me through it.",
       "from collections import deque\n\ndef ladder_length(begin, end, words):\n    words = set(words)\n"
       "    if end not in words:\n        return 0\n    q, seen = deque([(begin, 1)]), {begin}\n    while q:\n"
       "        w, n = q.popleft()\n        if w == end:\n            return n\n        for i in range(len(w)):\n"
       "            for c in 'abcdefghijklmnopqrstuvwxyz':\n                nxt = w[:i] + c + w[i + 1:]\n"
       "                if nxt in words and nxt not in seen:\n                    seen.add(nxt); q.append((nxt, n + 1))\n"
       "    return 0",
       "O(N * L * 26) time, O(N) space",
       ["breadth-first search for the shortest path", "a visited set", "generate neighbours by changing one letter"]),
]


def pick(difficulty="medium", avoid_titles=()):
    """A built-in problem of that difficulty not given before (any difficulty if those are used up), or None."""
    avoid = {t.lower() for t in avoid_titles if t}
    fresh = [p for p in BANK if p["title"].lower() not in avoid]
    same = [p for p in fresh if p["difficulty"] == difficulty]
    return dict(random.choice(same or fresh)) if (same or fresh) else None
