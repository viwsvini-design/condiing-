# Tubarao - meu bot pro 1x1 da arena

import math
import re
import socket

# coisas que da pra mudar pra testar
NOME = "Tubarao"        # nome do time (maximo 15 letras)
HOST = "localhost"
PORTA = 6000
GOLEIRO = True          # True = pode agarrar a bola dentro da propria area
DIST_CHUTE_GOL = 27.0   # distancia maxima para chutar a gol
FORCA_CONDUCAO = 28     # forca do toque ao conduzir a bola

ALCANCE_CHUTE = 1.05
ALCANCE_AGARRAR = 1.2


def montar_bandeiras():
    f = {
        "f c": (0, 0), "f c t": (0, -34), "f c b": (0, 34),
        "f l t": (-52.5, -34), "f l b": (-52.5, 34),
        "f r t": (52.5, -34), "f r b": (52.5, 34),
        "g l": (-52.5, 0), "g r": (52.5, 0),
        "f g l t": (-52.5, -7.01), "f g l b": (-52.5, 7.01),
        "f g r t": (52.5, -7.01), "f g r b": (52.5, 7.01),
        "f t 0": (0, -39), "f b 0": (0, 39),
        "f l 0": (-57.5, 0), "f r 0": (57.5, 0),
    }
    for lado, s in (("l", -1), ("r", 1)):
        f[f"f p {lado} t"] = (36 * s, -20.16)
        f[f"f p {lado} c"] = (36 * s, 0)
        f[f"f p {lado} b"] = (36 * s, 20.16)
        for n in (10, 20, 30, 40, 50):
            f[f"f t {lado} {n}"] = (n * s, -39)
            f[f"f b {lado} {n}"] = (n * s, 39)
        for n in (10, 20, 30):
            f[f"f {lado} t {n}"] = (57.5 * s, -n)
            f[f"f {lado} b {n}"] = (57.5 * s, n)
    return f


BANDEIRAS = montar_bandeiras()


def interpretar(texto):
    # o servidor manda tudo entre parenteses, aqui vira lista
    pilha = [[]]
    for t in re.findall(r'\(|\)|"[^"]*"|[^\s()\x00]+', texto):
        if t == "(":
            pilha.append([])
        elif t == ")":
            if len(pilha) > 1:
                item = pilha.pop()
                pilha[-1].append(item)
        else:
            pilha[-1].append(t)
    while len(pilha) > 1:
        item = pilha.pop()
        pilha[-1].append(item)
    return pilha[0][0] if pilha[0] else []


def numero(t):
    try:
        return float(t)
    except (TypeError, ValueError):
        return None


def normalizar(a):
    return (a + 180) % 360 - 180


def limitar(v, minimo, maximo):
    return max(minimo, min(maximo, v))


def distancia(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def polar(d, ang):
    r = math.radians(ang)
    return (d * math.cos(r), d * math.sin(r))


class Bot:
    def __init__(self):
        self.lado = "l"
        self.modo = "before_kick_off"
        self.x, self.y, self.ang = -10.0, 0.0, 0.0
        self.vx, self.vy = 0.0, 0.0
        self.vel = 0.0
        self.stamina = 8000.0
        self.bola = None          # (x, y)
        self.bola_v = (0.0, 0.0)
        self.bola_idade = 999     # ciclos desde a ultima vez que vi a bola
        self.adv = None           # (x, y)
        self.adv_idade = 999
        self.giro = 0.0           # ultimo giro enviado
        self.chutei_por_ultimo = False
        self.espera_chute = 0     # evita dois toques na cobranca
        self.espera_agarrar = 0

    # o que o bot sente, ve e ouve
    def sentir(self, msg):
        for item in msg[2:]:
            if not isinstance(item, list) or not item:
                continue
            if item[0] == "stamina":
                self.stamina = float(item[1])
            elif item[0] == "speed":
                self.vel = float(item[1])
                direcao = float(item[2]) if len(item) > 2 else 0.0
                self.prever(direcao)

    def prever(self, direcao_vel):
        # nem sempre chega visao, entao chuto onde as coisas estao agora
        self.ang = normalizar(self.ang + self.giro)
        self.giro = 0.0
        self.vx, self.vy = polar(self.vel, self.ang + direcao_vel)
        self.x += self.vx
        self.y += self.vy
        if self.bola:
            bx, by = self.bola
            vx, vy = self.bola_v
            self.bola = (bx + vx, by + vy)
            self.bola_v = (vx * 0.94, vy * 0.94)
        self.bola_idade += 1
        self.adv_idade += 1
        self.espera_chute = max(0, self.espera_chute - 1)
        self.espera_agarrar = max(0, self.espera_agarrar - 1)

    def ver(self, msg):
        marcos, bola, adv = [], None, None
        espelho = 1 if self.lado == "l" else -1
        for item in msg[2:]:
            if not isinstance(item, list) or not item or not isinstance(item[0], list):
                continue
            nome = item[0]
            vals = [numero(v) for v in item[1:]]
            if len(vals) < 2 or vals[0] is None or vals[1] is None:
                continue
            tipo = nome[0]
            if tipo in ("f", "g"):
                chave = " ".join(nome)
                if chave in BANDEIRAS:
                    ax, ay = BANDEIRAS[chave]
                    marcos.append((polar(vals[0], vals[1]), (ax * espelho, ay * espelho)))
            elif tipo in ("b", "B"):
                bola = vals
            elif tipo in ("p", "P"):
                # e 1x1, entao se vi alguem e o adversario
                adv = vals
        if len(marcos) >= 2:
            self.localizar(marcos)
        if bola:
            self.atualizar_bola(bola)
        elif self.bola:
            d, a = self.relativo(self.bola)
            if abs(a) < 35 and d > 3.5:   # era pra estar vendo a bola e nao to
                self.bola_idade = 999
        if adv:
            rx, ry = polar(adv[0], self.ang + adv[1])
            self.adv = (self.x + rx, self.y + ry)
            self.adv_idade = 0

    def localizar(self, marcos):
        # usa as bandeiras do campo pra saber onde estou e pra onde olho
        n = len(marcos)
        mrx = sum(r[0] for r, _ in marcos) / n
        mry = sum(r[1] for r, _ in marcos) / n
        max_ = sum(a[0] for _, a in marcos) / n
        may = sum(a[1] for _, a in marcos) / n
        ponto = cruz = 0.0
        for r, a in marcos:
            # bandeira longe erra mais, entao vale menos
            peso = 1.0 / (1.0 + math.hypot(*r)) ** 1.0
            rx, ry = r[0] - mrx, r[1] - mry
            ax, ay = a[0] - max_, a[1] - may
            ponto += peso * (rx * ax + ry * ay)
            cruz += peso * (rx * ay - ry * ax)
        self.ang = math.degrees(math.atan2(cruz, ponto))
        soma = px = py = 0.0
        for r, a in marcos:
            peso = 1.0 / (0.5 + math.hypot(*r)) ** 2
            gx, gy = polar(math.hypot(*r), self.ang + math.degrees(math.atan2(r[1], r[0])))
            px += peso * (a[0] - gx)
            py += peso * (a[1] - gy)
            soma += peso
        self.x, self.y = px / soma, py / soma

    def atualizar_bola(self, v):
        d, a = v[0], v[1]
        rx, ry = polar(d, self.ang + a)
        nova = (self.x + rx, self.y + ry)
        if len(v) >= 4 and v[2] is not None and v[3] is not None:
            radial = v[2]
            tangente = d * math.radians(v[3])
            ux, uy = polar(1, self.ang + a)
            vx = radial * ux - tangente * uy + self.vx
            vy = radial * uy + tangente * ux + self.vy
            self.bola_v = (vx * 0.94, vy * 0.94) if math.hypot(vx, vy) < 3.5 else (0.0, 0.0)
        elif self.bola_idade > 2:
            self.bola_v = (0.0, 0.0)
        self.bola = nova
        self.bola_idade = 0

    def ouvir(self, msg):
        if len(msg) < 4 or msg[2] != "referee":
            return
        novo = msg[3]
        if novo.startswith(("yellow_card", "red_card")):
            return
        self.modo = novo
        if novo.startswith("goal_l") or novo.startswith("goal_r") or novo == "half_time":
            self.bola, self.bola_v, self.bola_idade = (0.0, 0.0), (0.0, 0.0), 0
            self.chutei_por_ultimo = False
            self.espera_chute = 0

    # o que o bot faz
    def relativo(self, p):
        d = distancia((self.x, self.y), p)
        a = math.degrees(math.atan2(p[1] - self.y, p[0] - self.x))
        return d, normalizar(a - self.ang)

    def virar(self, ang):
        momento = limitar(ang * (1 + 5 * self.vel), -180, 180)
        self.giro = momento / (1 + 5 * self.vel)
        return f"(turn {momento:.1f})"

    def correr(self, forca):
        if self.stamina < 2200:
            forca = min(forca, 50)
        return f"(dash {forca:.0f})"

    def ir_para(self, p, forca=100, folga=0.6):
        d, a = self.relativo(p)
        if d <= folga:
            if self.bola:
                _, ab = self.relativo(self.bola)
                return self.virar(ab)
            return self.virar(60)
        tolerancia = max(8.0, math.degrees(math.atan2(0.7, d)))
        if abs(a) > tolerancia:
            if d < 4 and abs(a) > 150:      # perto e atras: corre de costas
                return "(dash -100)"
            return self.virar(a)
        return self.correr(forca)

    def chutar_para(self, alvo, forca):
        _, a = self.relativo(alvo)
        self.chutei_por_ultimo = True
        return f"(kick {forca:.0f} {a:.1f})"

    def ponto_interceptacao(self):
        bx, by = self.bola
        vx, vy = self.bola_v
        for n in range(1, 50):
            bx, by = bx + vx, by + vy
            vx, vy = vx * 0.94, vy * 0.94
            if distancia((self.x, self.y), (bx, by)) <= 0.85 * (n - 1) + 0.8:
                break
        return (limitar(bx, -52, 52), limitar(by, -33.5, 33.5))

    def canto_do_gol(self):
        # chuta no canto que o outro ta mais longe
        if self.adv and self.adv_idade < 15:
            return (52.5, -5.8 if self.adv[1] > 0 else 5.8)
        return (52.5, -5.8 if self.y > 0 else 5.8)

    def com_a_bola(self):
        alvo = self.canto_do_gol()
        if distancia((self.x, self.y), (52.5, 0)) < DIST_CHUTE_GOL:
            return self.chutar_para(alvo, 100)

        adv = self.adv if self.adv_idade < 10 else None
        direcao_gol = math.degrees(math.atan2(-self.y, 52.5 - self.x))
        if adv:
            d_adv = distancia((self.x, self.y), adv)
            ang_adv = math.degrees(math.atan2(adv[1] - self.y, adv[0] - self.x))
            if d_adv < 9 and abs(normalizar(ang_adv - direcao_gol)) < 40:
                # ele ta na frente, toco a bola pro lado
                opcoes = [normalizar(ang_adv + 50), normalizar(ang_adv - 50)]

                def nota(o):
                    px, py = polar(12, o)
                    fora = 100 if abs(self.y + py) > 31 else 0
                    return abs(normalizar(o - direcao_gol)) + fora

                melhor = min(opcoes, key=nota)
                px, py = polar(12, melhor)
                return self.chutar_para((self.x + px, self.y + py), 55 if d_adv < 4 else 42)

        px, py = polar(10, direcao_gol)
        return self.chutar_para((self.x + px, self.y + py), FORCA_CONDUCAO)

    def decidir(self):
        modo = self.modo
        if modo == "before_kick_off" or modo.startswith(("goal_l", "goal_r")):
            if distancia((self.x, self.y), (-10, 0)) > 1.5:
                self.x, self.y = -10.0, 0.0
                return "(move -10 0)"
            if abs(self.ang) > 10:
                return self.virar(-self.ang)
            return None
        if modo in ("half_time", "time_over"):
            return None

        if not self.bola or self.bola_idade > 6:
            if self.bola and self.bola_idade < 12:
                _, a = self.relativo(self.bola)
                if abs(a) > 40:
                    return self.virar(a)
            return self.virar(75)

        d, a = self.relativo(self.bola)
        meu = "_" + self.lado
        deles = "_r" if self.lado == "l" else "_l"
        parada = modo.startswith(("kick_off", "kick_in", "free_kick", "corner_kick",
                                  "goal_kick", "goalie_catch", "indirect_free_kick",
                                  "offside", "back_pass", "foul_charge", "catch_fault"))
        # em faltas (offside, back_pass...) a letra indica quem cometeu
        infracao = modo.startswith(("offside", "back_pass", "foul_charge",
                                    "catch_fault", "free_kick_fault"))
        if parada or infracao:
            nossa = modo.endswith(deles) if infracao else modo.endswith(meu)
            if not nossa:
                return self.defender_parada()
            if d <= ALCANCE_CHUTE:
                direcao = math.degrees(math.atan2(-self.y, 52.5 - self.x))
                if abs(normalizar(direcao - self.ang)) > 90:
                    return self.virar(normalizar(direcao - self.ang))
                self.espera_chute = 15
                return self.chutar_para(self.canto_do_gol(), 100)
            return self.ir_para(self.bola, 80, 0.7)

        adv_visivel = self.adv if self.adv_idade < 8 else None
        d_adv_bola = distancia(adv_visivel, self.bola) if adv_visivel else 99
        if d_adv_bola < 1.5:
            self.chutei_por_ultimo = False
            self.espera_chute = 0

        na_area = self.bola[0] < -36.5 and abs(self.bola[1]) < 19.5
        if (GOLEIRO and na_area and self.x < -36 and d < ALCANCE_AGARRAR
                and self.bola_idade <= 1 and not self.chutei_por_ultimo
                and not self.espera_agarrar):
            self.espera_agarrar = 8
            return f"(catch {a:.1f})"

        if d <= ALCANCE_CHUTE and self.bola_idade <= 2:
            if self.espera_chute:
                return self.virar(a)
            return self.com_a_bola()

        alvo = self.ponto_interceptacao()
        meu_gol = (-52.5, 0)
        if adv_visivel and d_adv_bola + 2 < d:
            # ele chega primeiro, volto pra defender
            if distancia((self.x, self.y), meu_gol) > distancia(self.bola, meu_gol) - 1:
                recuo = 9
            else:
                recuo = min(5, distancia(self.bola, meu_gol) * 0.4)
            dx, dy = meu_gol[0] - self.bola[0], meu_gol[1] - self.bola[1]
            n = math.hypot(dx, dy) or 1
            if d_adv_bola > 1.5 or d > 4:
                alvo = (self.bola[0] + dx / n * recuo, self.bola[1] + dy / n * recuo)
        if self.espera_chute and d < 2.5:
            return self.virar(a)
        return self.ir_para(alvo, 100, 0.5)

    def defender_parada(self):
        # bola parada deles: fico longe e na frente do meu gol
        bx, by = self.bola
        dx, dy = -52.5 - bx, -by
        n = math.hypot(dx, dy) or 1
        recuo = min(10.5, n)
        alvo = (bx + dx / n * recuo, by + dy / n * recuo)
        return self.ir_para(alvo, 60, 1.0)


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5)
    goleiro = " (goalie)" if GOLEIRO else ""
    inicio = f"(init {NOME} (version 15){goleiro})\0".encode()

    servidor = None
    for _ in range(12):
        sock.sendto(inicio, (HOST, PORTA))
        try:
            dados, servidor = sock.recvfrom(16384)
        except OSError:
            continue
        break
    if servidor is None:
        print("Nao consegui conectar no servidor.")
        return

    def enviar(c):
        sock.sendto((c + "\0").encode(), servidor)

    bot = Bot()
    sock.settimeout(30)
    while True:
        texto = dados.decode("utf-8", "ignore")
        try:
            msg = interpretar(texto)
            tipo = msg[0] if msg else ""
            if tipo == "init":
                bot.lado, bot.modo = msg[1], msg[3]
                enviar("(move -10 0)")
            elif tipo == "error":
                print(texto)
                if "no_more" in texto:
                    return
            elif tipo == "see":
                bot.ver(msg)
            elif tipo == "hear":
                bot.ouvir(msg)
                if bot.modo == "time_over":
                    enviar("(bye)")
                    return
            elif tipo == "sense_body":
                bot.sentir(msg)
                comando = bot.decidir()
                if comando:
                    enviar(comando)
        except Exception as erro:   # se der erro continua jogando
            print("erro:", erro)
        try:
            dados, _ = sock.recvfrom(16384)
        except OSError:
            return


if __name__ == "__main__":
    main()
