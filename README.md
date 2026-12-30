# goal-bot

[![CI](https://github.com/aghjones/goal-bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/aghjones/goal-bot/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/aghjones/goal-bot/badges/coverage.json)](https://github.com/aghjones/goal-bot/actions/workflows/ci.yml)

A Twitter bot that posts highlights when goals are scored in the NHL.

See the bot in action: [@nhl_goal_bot](https://twitter.com/nhl_goal_bot)

## How to run unit tests

```shell
> make test
```

## How to get test coverage report

```shell
> make coverage
```

This fails if coverage is below the minimum set in `.coveragerc`. CI runs the same check.

## How to lint source files

```shell
> make lint
```

## How to perform static analysis

```shell
> make analyze
```

## How to build the docker container

```shell
> make build
```

## How to deploy the docker container

```shell
> make deploy
```
