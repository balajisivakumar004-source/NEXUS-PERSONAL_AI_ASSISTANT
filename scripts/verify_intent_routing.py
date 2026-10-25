import sys
import os
sys.path.insert(0, os.path.abspath('.'))

from core.research.query_optimizer import QueryOptimizer

normal_queries = [
    'hello',
    'hi nexus, how are you today?',
    'write a python function to reverse a string',
    'what is 2 + 2?',
    'explain how quicksort works'
]

research_queries = [
    'who is the current prime minister of the UK?',
    'latest news today',
    'what is the current price of bitcoin?',
    'breaking news updates 2026'
]

print('Testing Normal Queries:')
for q in normal_queries:
    fresh = QueryOptimizer.is_freshness_required(q)
    print(f'  "{q}" -> Freshness required: {fresh}')
    assert not fresh, f'Expected no freshness for: {q}'

print('\nTesting Research Queries:')
for q in research_queries:
    fresh = QueryOptimizer.is_freshness_required(q)
    print(f'  "{q}" -> Freshness required: {fresh}')
    assert fresh, f'Expected freshness for: {q}'

print('\nIntent Routing Verification: ALL CHECKS PASSED')
