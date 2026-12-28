"""Worker processes that are watched, and a limit of time for the work of this process.

A pool of the library waits for ever for the rest of an answer when the system ends a worker in the middle of it. Here each worker has a pipe of its own: its end
ends the pipe, and what it had to do is told as not done."""
import _thread
import collections
import contextlib
import os
import signal
import threading
import time

SECONDS_TO_END = 5
KILLED = -getattr(signal, "SIGKILL", 9)   # the system does it when there is no memory


def exit_with_parent(parent_pid):
    """A worker ends when its parent is gone (killed by a timeout): it would wait forever otherwise
    (the same as in edge_scan.py; this file runs alone)."""
    import multiprocessing

    parent = multiprocessing.parent_process()

    def watch():
        if parent is not None and parent.pid == parent_pid:
            parent.join()
        else:
            while os.getppid() == parent_pid:
                time.sleep(1)
        os._exit(1)

    start_thread(watch)


def start_thread(work):
    """Whether it was started. threading.Thread waits for ever for the first step of a thread that found no memory for it."""
    try:
        _thread.start_new_thread(work, ())
    except (RuntimeError, MemoryError):
        return False
    return True


def answer_questions(pipe, parent_pid, answer_to, begin, arguments):
    """The process of a worker: an answer for each question of the lists that come, at once: what ends the process takes nothing with it that is done."""
    exit_with_parent(parent_pid)
    if begin is not None:
        begin(*arguments)
    while True:
        for question in pipe.recv():
            try:
                pipe.send((answer_to(question), None))
            except Exception as error:   # of the work, or a result too deep to send
                pipe.send((None, "{}: {}".format(type(error).__name__, error)))


class Worker:
    """answer_to: the function that answers a question; begin, arguments: what a process that is not a fork does first."""

    def __init__(self, answer_to, method="fork", begin=None, arguments=()):
        import multiprocessing

        context = multiprocessing.get_context(method)
        self.answers, theirs = context.Pipe()
        self.process = context.Process(target=answer_questions, args=(theirs, os.getpid(), answer_to, begin, arguments), daemon=True)
        try:
            self.process.start()
        except BaseException:
            self.answers.close()
            raise
        finally:
            theirs.close()   # else its end would not end the pipe
        self.questions, self.since, self.is_ended, self.is_killed = [], 0, False, False

    def give(self, questions):
        self.questions, self.since = list(questions), time.monotonic()
        with contextlib.suppress(OSError):   # it has ended: answer() says so
            self.answers.send(self.questions)

    def answer(self):
        """(its answer, None) to the first question that is open, or (None, why there is none)"""
        try:
            answer, problem = self.answers.recv()
        except (EOFError, OSError):
            self.stop()
            self.is_ended, self.is_killed = True, self.process.exitcode == KILLED
            return None, "its process ended with {}".format(self.process.exitcode)
        except Exception as error:   # no memory for the answer, or one that cannot be read
            self.stop()
            self.is_ended = True
            return None, "{}: {}".format(type(error).__name__, error)
        self.since = time.monotonic()
        return answer, problem

    def stop(self):
        self.answers.close()
        self.process.terminate()
        self.process.join(SECONDS_TO_END)
        if self.process.is_alive():
            self.process.kill()
            self.process.join()


def answered(workers):
    """Those with an answer or without a process, after a second at most."""
    import multiprocessing.connection

    ready = multiprocessing.connection.wait([worker.answers for worker in workers], timeout=1)
    return [worker for worker in workers if worker.answers in ready]


def stop_all(workers):
    for worker in workers:
        worker.process.terminate()   # all at once, stop() waits for each
    for worker in workers:
        worker.stop()


class Task:
    """A question to a pool. problem: why it has no answer; is_ended: its worker was ended or took too long; is_begun: False when no process could be started."""

    def __init__(self, pool, question, seconds):
        self.pool, self.question, self.seconds = pool, question, seconds
        self.answer = self.problem = None
        self.is_done = self.is_ended = False
        self.is_begun = True

    def tell(self, answer, problem, is_ended=False, is_begun=True):
        self.answer, self.problem, self.is_ended, self.is_begun, self.is_done = answer, problem, is_ended, is_begun, True

    def result(self):
        self.pool.wait_for_one([self])
        if self.problem is not None:
            raise RuntimeError(self.problem)
        return self.answer


class Pool:
    """At most count workers, started when there is work for them. No thread serves them: answers are taken while somebody waits for one."""

    def __init__(self, count, start_worker):
        self.count, self.start_worker = count, start_worker
        self.at_work, self.idle, self.waiting = {}, [], collections.deque()   # at_work: {worker: its task}
        self.problem = "no process could be started"

    def submit(self, question, seconds=None):
        """seconds: after so long its worker is ended."""
        task = Task(self, question, seconds)
        self.waiting.append(task)
        self._give()
        return task

    def _give(self):
        while self.waiting:
            if not self.count:
                self.waiting.popleft().tell(None, self.problem, is_begun=False)
                continue
            if not self.idle:
                if len(self.at_work) >= self.count:
                    return
                try:
                    self.idle.append(self.start_worker())
                except (OSError, RuntimeError, NotImplementedError, ImportError, MemoryError) as error:   # no more processes here
                    self.count = len(self.at_work)
                    self.problem = "no process could be started, {}: {}".format(type(error).__name__, error)
                    continue
            worker, task = self.idle.pop(), self.waiting.popleft()
            worker.give([task.question])
            self.at_work[worker] = task

    def wait_for_one(self, tasks):
        """The first of the tasks that has come to its end."""
        while True:
            for task in tasks:
                if task.is_done:
                    return task
            self._take()

    def _take(self):
        ready, now = answered(list(self.at_work)), time.monotonic()
        late = [worker for worker, task in self.at_work.items() if worker not in ready and task.seconds is not None and now > worker.since + task.seconds]
        for worker in ready + late:
            task = self.at_work.pop(worker)
            if worker in late:
                worker.stop()
                task.tell(None, "more than {} seconds".format(round(task.seconds)), is_ended=True)
                continue
            answer, problem = worker.answer()
            task.tell(answer, problem, worker.is_ended)
            if not worker.is_ended:
                self.idle.append(worker)
            elif worker.is_killed:
                self.count = max(1, self.count - 1)
        self._give()

    def cancel(self, tasks):
        """Those nobody has begun: they come back as not begun."""
        for task in [task for task in self.waiting if task in tasks]:
            self.waiting.remove(task)
            task.tell(None, "given to nobody", is_begun=False)

    def close(self):
        stop_all([*self.at_work, *self.idle])
        self.at_work, self.idle, self.waiting = {}, [], collections.deque()


_not_stopped, LOCK_FILE = set(), threading.Semaphore.acquire.__code__.co_filename


def holds_a_lock(function):
    """The clock does not stop this function between taking a lock and giving it back: the next who asks for the lock would wait for ever."""
    _not_stopped.add(function.__code__)
    return function


class TooLong(BaseException):
    """Not an Exception: the checks catch those of the code they read."""


class Clock:
    """with Clock(seconds): TooLong comes after so much processor time of this process; a slow computer takes nothing away. In the main thread only."""

    def __init__(self, seconds):
        self.seconds = seconds
        self.is_on, self.before, self.ended = False, None, None
        self.number = getattr(signal, "SIGPROF", signal.SIGTERM)

    def _ring(self, _number, frame):
        while frame is not None and frame.f_code.co_filename == LOCK_FILE:   # the lock itself is at work
            frame = frame.f_back
        if self.is_on and (frame is None or frame.f_code not in _not_stopped):   # else it rings again soon
            raise TooLong

    def __enter__(self):
        if threading.current_thread() is not threading.main_thread():
            return self
        self.before = signal.signal(self.number, self._ring)
        self.is_on = True
        if hasattr(signal, "setitimer"):
            signal.setitimer(signal.ITIMER_PROF, self.seconds, min(1, self.seconds))   # again: what runs when an object goes swallows an exception
        else:
            self.ended = threading.Event()
            start_thread(self._watch)
        return self

    def _watch(self):
        end, left = time.process_time() + self.seconds, self.seconds
        while not self.ended.wait(max(left, 1)):
            left = end - time.process_time()
            if left <= 0:
                _thread.interrupt_main(self.number)

    def stop(self):
        self.is_on = False
        if self.before is None:
            return
        if self.ended is None:
            signal.setitimer(signal.ITIMER_PROF, 0)
        else:
            self.ended.set()
        signal.signal(self.number, self.before)
        self.before = None

    def __exit__(self, *_error):
        self.stop()


def is_in_time(seconds, work, *arguments, **keywords):
    """(what work returns, True), or (None, False) when it took longer."""
    clock = Clock(seconds)
    try:
        with clock:
            return work(*arguments, **keywords), True
    except TooLong:
        clock.stop()   # it may have come while the clock was being stopped
        return None, False
