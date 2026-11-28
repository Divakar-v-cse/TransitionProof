"""Business services - the real behaviour of the platform.

A service owns one concept (project, evidence, user, risk) and is the only
place that talks to the database for it. Routers call services; services never
import FastAPI. That separation is what makes the code testable.
"""
