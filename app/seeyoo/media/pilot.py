"""Leva a camera ate uma posicao guardada e segue quem aparece.

A camera so entende "um passo para la" e nao diz onde esta, e o passo varia. Por
isso tudo aqui e conferido pela imagem: anda, olha, corrige (media/place.py).
"""

import logging
import threading
import time

from . import place

STEP = 0.025           # quanto a camera costuma andar por comando, em imagens
NEAR = (0.014, 0.02)   # chegou: menor que meio passo
GOOD = (0.05, 0.07)    # aceitavel, se a camera nao consegue chegar mais perto
FAR = 0.12             # mais longe que isso, varios passos de uma vez
BLOCKED_STEPS = 10     # tantos passos sem sair do lugar = fim de curso
GO_SECS = 300
SWEEP_SECS = 130       # uma volta inteira leva perto disso
SAME_STEPS = 9         # imagem igual depois de tantos passos = fim de curso
LIGHT_SECS = 60        # parada, confere de vez em quando se a luz mudou
MOST_LIGHTS = 3        # retratos por posicao: dia, noite e um meio-termo

FOLLOW_FROM = (0.2, 0.28)   # distancia do centro que faz a camera virar
FOLLOW_UNTIL = (0.13, 0.2)
FOLLOW_SECS = 60
LOST_SECS = 30         # sem ver ninguem por esse tempo, volta
STILL_SECS = 600       # alguem que nunca mais se mexeu pode ser uma foto na parede
HANDS_SECS = 30        # a pessoa mexeu na camera: nao disputa com ela

AIM_NEAR = (0.018, 0.028)  # apontar arrastando nao precisa da exatidao de uma posicao
AIM_STEP = 0.04
AIM_SECS = 45
AIM_BLOCKED = 5        # apontar desiste antes: a pessoa esta olhando

IDLE, GOING, SEARCHING, FOLLOWING, RETURNING = "", "going", "searching", "following", "returning"
AIMING = "aiming"
_COMMANDS = (("LEFT", "RIGHT"), ("UP", "DOWN"))


class Pilot:
    """see() e notice() vem de outras threads; o trabalho roda numa thread propria.

    drive(comando) manda um passo e espera; look() -> [(tipo, caixa)] ou None;
    hold() mantem aberto o evento de movimento; report(o que, valor) avisa a tela.
    """

    def __init__(self, drive, look, hold, report, settle=0.9):
        self._drive_camera, self._look, self._hold, self._report = drive, look, hold, report
        self._settle = settle
        self._pace = min(0.15, settle / 4)  # entre um retrato e outro, girando
        self.map = place.Map()
        self.file = None
        self.follow = ()  # tipos que valem: person, animal
        self._cv = threading.Condition()
        self._thread = None
        self._closed = False
        self._turn = 0       # muda a cada ordem nova: a antiga para
        self._job = None
        self._sight = None
        self._view = None    # (instante, Picture)
        self._tracked = None
        self._next = 0.0
        self._moving_until = 0.0
        self._hands_until = 0.0
        self._here = self._last_here = None
        self._trail = []     # [(x, y, Picture)] vistos sem saber onde, medidos entre si
        self._sign = [1, 1]  # -1 se a camera responde ao contrario
        self._at = None      # (id, retratos) onde esta parada
        self._origin = None  # de onde saiu para seguir alguem
        self._origin_at = None  # e que posicao guardada era
        self._seen_at = self._stirred_at = 0.0
        self._state = IDLE

    # -------------------------------------------------------- de outras threads

    def wants(self, now):
        return now >= self._next

    def see(self, luma, now):
        """Imagem da camera sem girar."""
        picture = place.Picture.of(luma)
        with self._cv:
            busy = self._state != IDLE or now < self._moving_until
            self._next = now + (self._pace if busy else LIGHT_SECS)
            self._view = (now, picture)
            self._start()
            self._cv.notify_all()

    def moved(self, now):
        """A pessoa esta girando a camera pelos botoes."""
        with self._cv:
            self._halt()
            self._origin = None
            self._hands_until = now + HANDS_SECS
            self._stir(now)
        self._set_at(None)

    def go(self, position_id, name, pictures):
        with self._cv:
            self._halt()
            self._origin = None
            self._hands_until = time.monotonic() + HANDS_SECS
            pictures = list(pictures)
            self._job = lambda turn: self._visit(turn, position_id, name, pictures)
            self._start()
            self._cv.notify_all()

    def aim(self, dx, dy):
        """Vira ate andar (dx, dy) imagens a partir de onde aponta agora."""
        with self._cv:
            self._halt()
            self._origin = None
            self._hands_until = time.monotonic() + HANDS_SECS
            self._job = lambda turn: self._turn_by(turn, [dx, dy])
            self._stir(time.monotonic())
            self._start()
            self._cv.notify_all()

    def cancel(self):
        with self._cv:
            self._halt()
            self._origin = None

    def arrived(self, position_id, pictures):
        """A pessoa acabou de guardar esta posicao: ja esta nela."""
        self._set_at((position_id, list(pictures)))

    def notice(self, kind, box, now):
        """Alguem se mexendo; caixa na imagem sem girar."""
        if kind in self.follow:
            with self._cv:
                self._sight = (kind, box, now)
                self._seen_at = self._stirred_at = now
                self._start()
                self._cv.notify_all()

    def close(self):
        with self._cv:
            self._closed = True
            self._halt()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(5)
        self._save()

    def _halt(self):
        self._turn += 1
        self._job = self._sight = None
        self._cv.notify_all()

    def _stir(self, now):
        self._moving_until = now + 3
        self._next = min(self._next, now)

    def _start(self):
        if self._thread is None and not self._closed:
            self._thread = threading.Thread(target=self._run, name="piloto", daemon=True)
            self._thread.start()

    # ------------------------------------------------------------------ thread

    def _run(self):
        if self.file is not None:
            self.map.load(self.file)
        while True:
            with self._cv:
                ready = lambda: (self._closed or self._job or self._sight  # noqa: E731
                                 or self._view is not self._tracked)
                self._cv.wait_for(ready, 1.0 if self._origin else None)
                if self._closed:
                    return
                turn, job, sight = self._turn, self._job, self._sight
                self._job = self._sight = None
            try:
                if job:
                    job(turn)
                elif sight:
                    self._maybe_follow(turn, *sight)
                elif self._origin and time.monotonic() - self._seen_at > LOST_SECS:
                    self._maybe_return(turn)
                else:
                    self._track()
                    self._check_light()
            except _Stopped:
                pass
            except Exception:  # noqa: BLE001  (o video e a gravacao seguem)
                logging.exception("falha ao girar a câmera")
            self._set_state(IDLE)
            if self.map.changed and time.monotonic() > self._moving_until:
                self._save()

    def _save(self):
        if self.file is not None and self.map.changed:
            try:
                self.file.parent.mkdir(parents=True, exist_ok=True)
                self.map.save(self.file)
            except OSError:
                logging.warning("não salvei o mapa da câmera", exc_info=True)

    def _set_state(self, state, name=""):
        if state != self._state:
            with self._cv:
                self._state = state
                self._next = min(self._next, time.monotonic())
            self._report("state", (state, name))

    def _set_at(self, at):
        before, self._at = self._at, at
        if (before and before[0]) != (at and at[0]):
            self._report("at", at[0] if at else "")

    def _check(self, turn):
        if turn != self._turn or self._closed:
            raise _Stopped

    def _wait(self, turn, secs):
        with self._cv:
            self._cv.wait_for(lambda: turn != self._turn or self._closed, secs)
        self._check(turn)

    def _fresh(self, turn, delay=0.0):
        """Retrato tirado daqui a `delay` segundos."""
        since = time.monotonic() + delay
        with self._cv:
            self._stir(time.monotonic())
            got = self._cv.wait_for(lambda: turn != self._turn or self._closed or (
                self._view and self._view[0] > since), delay + 4)
        self._check(turn)
        if not got:
            raise _Failed("A imagem parou de chegar.")
        self._track()
        return self._view[1]

    def _drive(self, turn, command, steps=1):
        for _ in range(steps):
            self._check(turn)
            with self._cv:
                self._stir(time.monotonic())
            if not self._drive_camera(command):
                raise _Failed("A câmera não respondeu ao comando de girar.")

    def _track(self):
        """Atualiza em que ponto do mapa a camera esta e aprende lugares novos."""
        view, before = self._view, self._tracked
        if view is None or view is before:
            return
        self._tracked, picture = view, view[1]
        here = self.map.locate(picture, self._here)
        step = place.offset(before[1], picture) if before is not None else None
        if step is not None and not place.sure(step):
            step = None
        if here is None and self._here is not None and step:
            here = (self._here[0] + step[0], self._here[1] + step[1])
        if here is None and self._here is not None:
            here = self.map.locate(picture)  # virou de repente: procura no mapa todo
        if here is None and not len(self.map):
            here = (0.0, 0.0)
        self._follow_trail(here, step, picture)
        self._here = here
        if here is not None:
            self._last_here = here
            self.map.learn(picture, here)

    def _follow_trail(self, here, step, picture):
        """Perdida, guarda o caminho; quando se acha, o caminho entra no mapa."""
        x, y = self._trail[-1][:2] if self._trail and step else (0.0, 0.0)
        if step:
            x, y = x + step[0], y + step[1]
        if here is None:
            self._trail = [*(self._trail if step else []), (x, y, picture)][-1500:]
            return
        if step:
            for a, b, seen in reversed(self._trail):  # do mais perto para o mais longe
                self.map.learn(seen, (here[0] + a - x, here[1] + b - y))
        self._trail = []

    # ------------------------------------------------------ ir ate uma posicao

    def _visit(self, turn, position_id, name, pictures):
        self._set_at(None)
        self._set_state(GOING, name)
        try:
            found = self._approach(turn, pictures, name)
        except _Failed as e:
            self._report("failed", f"Não consegui ir para {name}: {e}")
            return
        if found:
            self._set_at((position_id, pictures))
        else:
            self._report("failed", f"Não achei {name}. Gire a câmera até perto e tente de novo, "
                                   "ou guarde a posição outra vez.")

    @staticmethod
    def _direct(pictures, view):
        """(x, y) que falta andar, se a posicao ja aparece na imagem."""
        best = max((place.offset(view, p) for p in pictures), key=lambda o: o[2])
        if place.sure(best):
            return best[:2]
        near = [place.offset(view, p) for p in pictures if place.same_place(view, p)]
        return max(near, key=lambda o: o[2])[:2] if near else None

    def _on_map(self, pictures):
        return next((spot for spot in map(self.map.locate, pictures) if spot), None)

    def _gap(self, pictures, view, spot):
        """((x, y) que falta, conferido na imagem?) ou None se esta perdida."""
        direct = self._direct(pictures, view)
        if direct:
            return direct, True
        if spot and self._here:
            gap = spot[0] - self._here[0], spot[1] - self._here[1]
            if max(abs(gap[0]), abs(gap[1])) > 0.05:  # no mapa ja chegou, mas a imagem nega
                return gap, False
        return None

    def _command(self, axis, gap):
        return _COMMANDS[axis][gap * self._sign[axis] > 0]

    def _approach(self, turn, pictures, name=""):
        spot, searches = self._on_map(pictures), 0
        idle, wrong, blocked = [0, 0], [0, 0], [False, False]
        end = time.monotonic() + GO_SECS
        view = self._fresh(turn)
        while time.monotonic() < end:
            found = self._gap(pictures, view, spot)
            if found is None:
                # a segunda vez e para quando um lugar parecido enganou a primeira
                if searches == 2 or not self._search(turn, pictures, spot, name):
                    return False
                searches, spot, view = searches + 1, self._on_map(pictures), self._fresh(turn)
                continue
            gap, sure = found
            todo = [a for a in (0, 1) if abs(gap[a]) > NEAR[a] and not blocked[a]]
            if not todo:
                return sure and all(abs(gap[a]) <= GOOD[a] for a in (0, 1))
            axis = max(todo, key=lambda a: abs(gap[a]))
            size = abs(gap[axis])
            steps = min(4, int(size / STEP * 0.8)) if size > FAR else 1
            self._drive(turn, self._command(axis, gap[axis]), steps)
            view = self._fresh(turn, 0.3 * self._settle if size > FAR else self._settle)
            after = self._gap(pictures, view, spot)
            if after is None or after[1] != sure:
                continue
            gained = size - abs(after[0][axis])
            same_side = after[0][axis] * gap[axis] > 0
            idle[axis] = idle[axis] + steps if abs(gained) < 0.006 else 0
            blocked[axis] = idle[axis] >= BLOCKED_STEPS
            wrong[axis] = wrong[axis] + 1 if gained < -0.012 and same_side else 0
            if wrong[axis] >= 3:  # esta camera gira ao contrario do que se pede
                self._sign[axis] *= -1
                wrong[axis] = 0
        return False

    def _turn_by(self, turn, left):
        self._set_at(None)
        self._set_state(AIMING)
        blocked, idle, wrong = [False, False], 0, 0
        end = time.monotonic() + AIM_SECS
        try:
            view = self._fresh(turn)
            while time.monotonic() < end:
                todo = [a for a in (0, 1) if abs(left[a]) > AIM_NEAR[a] and not blocked[a]]
                if not todo:
                    return
                axis = max(todo, key=lambda a: abs(left[a]))
                steps = max(1, min(4, int(abs(left[axis]) / AIM_STEP)))
                self._drive(turn, self._command(axis, left[axis]), steps)
                before, view = view, self._fresh(turn, 0.4 * self._settle)
                moved = place.offset(before, view)
                if not place.sure(moved):
                    return  # alguem passou na frente ou a imagem e lisa: melhor parar
                if abs(moved[axis]) < 0.006:
                    idle += steps
                    blocked[axis] = idle >= AIM_BLOCKED
                    continue
                idle = 0
                if moved[axis] * left[axis] < 0:
                    wrong += 1
                    if wrong == 2:  # esta camera gira ao contrario do que se pede
                        self._sign[axis] *= -1
                left = [left[a] - moved[a] for a in (0, 1)]
        except _Failed as e:
            self._report("failed", str(e))

    def _search(self, turn, pictures, spot, name):
        """Varre de ponta a ponta ate a posicao aparecer."""
        self._set_state(SEARCHING, name)
        first = 1 if spot and self._last_here and spot[0] > self._last_here[0] else -1
        for side in (first, -first):
            command = self._command(0, side)
            started, old = time.monotonic(), []
            while time.monotonic() - started < SWEEP_SECS:
                self._drive(turn, command)
                view = self._fresh(turn)
                if self._gap(pictures, view, spot):
                    self._set_state(GOING, name)
                    return True
                old = [*old, view][-SAME_STEPS - 1:]
                if len(old) > SAME_STEPS and not view.flat:
                    dx, dy, score = place.offset(old[0], view)
                    if score > 0.9 and abs(dx) < 0.01 and abs(dy) < 0.01:
                        break
        self.map.clear()  # a camera mudou de lugar na sala: o mapa nao serve mais
        self._here = self._last_here = None
        self._trail = []
        return False

    def _check_light(self):
        """Parada numa posicao, a luz mudou: guarda como ela fica assim tambem."""
        now, at, view = time.monotonic(), self._at, self._view
        if at is None or view is None or now < self._moving_until or view[1].flat:
            return
        position_id, pictures = at
        found = max((place.offset(p, view[1]) for p in pictures), key=lambda o: o[2])
        if place.sure(found):
            if abs(found[0]) > GOOD[0] or abs(found[1]) > GOOD[1]:
                self._set_at(None)  # viraram por outro aplicativo
        elif any(place.same_place(p, view[1]) for p in pictures):
            self._at = (position_id, pictures[:1] + [*pictures[1:], view[1]][-(MOST_LIGHTS - 1):])
            self._report("light", (position_id, view[1]))
        else:
            self._set_at(None)

    # ------------------------------------------------------------------ seguir

    def _maybe_follow(self, turn, kind, box, when):
        now = time.monotonic()
        if now < self._hands_until or kind not in self.follow or now - when > 3:
            return
        off = _off_centre(box)
        if all(abs(off[a]) <= FOLLOW_FROM[a] for a in (0, 1)):
            return
        try:
            if self._origin is None:
                self._origin, self._origin_at = [self._fresh(turn)], self._at
            self._set_at(None)
            self._set_state(FOLLOWING)
            self._chase(turn, kind, box)
        except _Failed:
            self._hands_until = time.monotonic() + HANDS_SECS
        self._settle_down()

    def _settle_down(self):
        with self._cv:
            self._sight = None  # visto enquanto girava: a caixa ja nao vale
            self._seen_at = max(self._seen_at, time.monotonic())

    def _chase(self, turn, kind, box):
        end, blocked, idle = time.monotonic() + FOLLOW_SECS, [False, False], 0
        view = self._fresh(turn)
        while time.monotonic() < end:
            off = _off_centre(box)
            todo = [a for a in (0, 1) if abs(off[a]) > FOLLOW_UNTIL[a] and not blocked[a]]
            if not todo:
                return
            axis = max(todo, key=lambda a: abs(off[a]))
            steps = max(1, min(6, round(abs(off[axis]) * 0.7 / STEP)))
            for _ in range(steps):
                self._hold(kind)
                self._drive(turn, self._command(axis, off[axis]))
            before, view = view, self._fresh(turn, 0.5 * self._settle)
            moved = place.offset(before, view)
            if place.sure(moved) and abs(moved[axis]) < 0.006:
                idle += steps
                blocked[axis] = idle >= BLOCKED_STEPS
            else:
                idle = 0
            shift = moved[:2] if place.sure(moved) else (0.0, 0.0)
            box = (box[0] - shift[0], box[1] - shift[1], box[2] - shift[0], box[3] - shift[1])
            box = self._find(turn, kind, box)
            if box is None:
                return
        self._hands_until = time.monotonic() + HANDS_SECS

    def _find(self, turn, kind, near):
        """Onde esta agora; a mais perto de onde deveria estar."""
        for _ in range(3):
            found = [b for k, b in self._look() or () if k == kind]
            self._check(turn)
            if found:
                self._seen_at = time.monotonic()
                self._hold(kind)
                x, y = _off_centre(near)
                return min(found, key=lambda b: abs(_off_centre(b)[0] - x) + abs(_off_centre(b)[1] - y))
            self._wait(turn, self._settle)
        return None

    def _maybe_return(self, turn):
        """Ninguem se mexe faz tempo. Ainda esta ali, quieto? Entao fica."""
        kinds = [k for k, _ in self._look() or ()]
        self._check(turn)
        now = time.monotonic()
        if any(k in self.follow for k in kinds) and now - self._stirred_at < STILL_SECS:
            self._seen_at = now
            return
        origin, self._origin = self._origin, None
        self._set_state(RETURNING)
        try:
            if self._approach(turn, origin):
                self._set_at(self._origin_at)
        except _Failed as e:
            self._report("failed", f"A câmera não voltou para onde estava: {e}")


class _Stopped(Exception):
    """Veio outra ordem."""


class _Failed(Exception):
    """Nao da para continuar; o texto vai para a tela."""


def _off_centre(box):
    return (box[0] + box[2]) / 2 - 0.5, (box[1] + box[3]) / 2 - 0.5
