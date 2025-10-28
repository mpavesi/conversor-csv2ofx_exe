import customtkinter as ctk
from tkinter import filedialog, messagebox
import csv
import datetime
import os # Usado para sugerir o nome do arquivo de saída
import hashlib
import html

# --- INÍCIO DA LÓGICA DE CONVERSÃO (DO SEU SCRIPT) ---

def analisar_transacoes(cabecalho_str, linhas_csv, tipo_conta, delimitador, formato_decimal, palavras_a_ignorar=None):
    MAPEAMENTO_CAMPOS = {
        'data': ['data', 'date'],
        'descricao': ['histórico', 'historico', 'descrição', 'descricao', 'description', 'memo'],
        'valor': ['valor', 'montante', 'amount', 'value'],
        'id_transacao': ['id', 'id da transação', 'id_da_transacao', 'checknum']
    }
    cabecalho_original = [h.strip() for h in cabecalho_str.split(delimitador)]
    cabecalho_busca = [h.lower() for h in cabecalho_original]
    mapa_final = {}
    for campo, nomes in MAPEAMENTO_CAMPOS.items():
        for nome in nomes:
            if nome in cabecalho_busca:
                mapa_final[campo] = cabecalho_original[cabecalho_busca.index(nome)]
                break
    
    if not all(k in mapa_final for k in ['data', 'descricao', 'valor']):
        raise ValueError("Cabeçalho do CSV inválido. Faltam colunas essenciais: 'data', 'descricao' ou 'valor'.")

    transacoes = []
    palavras_a_ignorar_lower = [palavra.lower() for palavra in (palavras_a_ignorar or [])]
    leitor_csv = csv.DictReader(linhas_csv, fieldnames=cabecalho_original, delimiter=delimitador)
    
    for i, linha in enumerate(leitor_csv):
        try:
            descricao_raw = linha[mapa_final['descricao']].strip()
            if palavras_a_ignorar_lower and any(p in descricao_raw.lower() for p in palavras_a_ignorar_lower):
                continue
            
            descricao_limpa = html.escape(' '.join(descricao_raw.replace('*', '').split()))
            data_obj = datetime.datetime.strptime(linha[mapa_final['data']], '%d/%m/%Y')
            
            # --- LÓGICA DE VALOR MELHORADA ---
            # Pega o valor bruto do CSV, por exemplo "R$ 1.234,56", "9" ou "1,234.56"
            valor_bruto = linha[mapa_final['valor']]
            
            # Limpa o valor de caracteres comuns (R$, espaços)
            valor_limpo = valor_bruto.strip().replace('R$', '').strip()

            # Normaliza o valor para um formato float padrão (com ponto decimal),
            # baseado na escolha do usuário. Isso lida com "1.234,56", "1,234.56" e "9".
            if formato_decimal == 'virgula':
                # Formato brasileiro (1.234,56): remove pontos de milhar, troca vírgula por ponto.
                valor_normalizado = valor_limpo.replace('.', '').replace(',', '.')
            else: # formato_decimal == 'ponto'
                # Formato americano (1,234.56): remove vírgulas de milhar.
                valor_normalizado = valor_limpo.replace(',', '')
            
            # Converte a string normalizada para float.
            # Se o valor for vazio após a limpeza, considera como 0.0 para evitar erros.
            valor_float = float(valor_normalizado) if valor_normalizado else 0.0
            
            if tipo_conta == 'credito':
                valor_float = -valor_float
            
            id_transacao_val = linha.get(mapa_final.get('id_transacao', ''))
            fitid_hash = hashlib.md5(f"{data_obj}{descricao_raw}{valor_float}{i}".encode('utf-8')).hexdigest()
            
            transacoes.append({
                'data': data_obj, 
                'descricao': descricao_limpa, 
                'valor': valor_float, 
                'fitid': fitid_hash,
                'id_transacao': id_transacao_val
            })
        except (ValueError, KeyError, IndexError) as e:
            print(f"Aviso: Linha ignorada por erro de formatação. Linha: {linha}. Erro: {e}")
            continue
    
    transacoes.sort(key=lambda t: t['data'])
    return transacoes

def gerar_ofx(transacoes, tipo_conta):
    if not transacoes:
        return ""
    
    fuso_horario_str = "120000[-3:BRT]"
    data_servidor = transacoes[-1]['data'].strftime('%Y%m%d') + fuso_horario_str
    
    header = f"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:UTF-8
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><DTSERVER>{data_servidor}</DTSERVER><LANGUAGE>POR</LANGUAGE></SONRS></SIGNONMSGSRSV1>
"""
    footer = "</OFX>"
    
    tran_list_header = f"<BANKTRANLIST><DTSTART>{transacoes[0]['data'].strftime('%Y%m%d%H%M%S')}[-3:BRT]</DTSTART><DTEND>{transacoes[-1]['data'].strftime('%Y%m%d%H%M%S')}[-3:BRT]</DTEND>"
    tran_list_footer = "</BANKTRANLIST>"
    
    trans_content_list = []
    for t in transacoes:
        trntype = "CREDIT" if t['valor'] > 0 else "DEBIT"
        
        # A formatação de saída para OFX é sempre com vírgula como separador decimal
        # e duas casas decimais (ex: 9.0 -> "9,00" | 123.45 -> "123,45"), 
        # independentemente de como o valor veio no CSV.
        valor_ofx = f"{t['valor']:.2f}".replace('.', ',')

        data_ofx = t['data'].strftime('%Y%m%d') + fuso_horario_str
        
        trans_content_list.append(
            f"<STMTTRN>"
            f"<TRNTYPE>{trntype}</TRNTYPE>"
            f"<DTPOSTED>{data_ofx}</DTPOSTED>"
            f"<TRNAMT>{valor_ofx}</TRNAMT>"
            f"<FITID>{t['fitid']}</FITID>"
            f"<CHECKNUM>{t.get('id_transacao') or ''}</CHECKNUM>"
            f"<MEMO>{t['descricao']}</MEMO>"
            f"</STMTTRN>"
        )

    ledger_bal = f"<LEDGERBAL><BALAMT>0.00</BALAMT><DTASOF>{data_servidor}</DTASOF></LEDGERBAL>"

    transacoes_e_saldo = "\n".join([
        tran_list_header,
        *trans_content_list,
        tran_list_footer,
        ledger_bal
    ])

    if tipo_conta == 'credito':
        acct_header = "<CREDITCARDMSGSRSV1><CCSTMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><CCSTMTRS><CURDEF>BRL</CURDEF><CCACCTFROM><ACCTID>CARTAO-FINAL-0000</ACCTID></CCACCTFROM>"
        acct_footer = "</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1>"
    else:
        acct_header = "<BANKMSGSRSV1><STMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><STMTRS><CURDEF>BRL</CURDEF><BANKACCTFROM><BANKID>000</BANKID><ACCTID>CONTA-FINAL-0000</ACCTID><ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM>"
        acct_footer = "</STMTRS></STMTTRNRS></BANKMSGSRSV1>"

    conteudo_final_da_conta = "\n".join([acct_header, transacoes_e_saldo, acct_footer])

    return "\n".join([header, conteudo_final_da_conta, footer])

# --- FIM DA LÓGICA DE CONVERSÃO ---


class ConversorApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        # --- Configuração da Janela Principal ---
        self.title("Conversor CSV para OFX")
        # Aumenta a altura da janela para caber as novas opções
        self.geometry("600x640") 
        self.center_window(600, 640)

        # Define o tema (System, Dark, Light)
        ctk.set_appearance_mode("System")
        
        # Variáveis para armazenar os caminhos dos arquivos
        self.input_csv_path = None
        self.output_ofx_path = None

        # --- Layout da Interface ---
        self.grid_columnconfigure(0, weight=1)
        # self.grid_rowconfigure(3, weight=1) # Remove o peso da linha 3

        # 1. Seleção de Arquivo de Entrada (CSV)
        self.label_input = ctk.CTkLabel(self, text="Arquivo CSV de Entrada:")
        self.label_input.grid(row=0, column=0, padx=20, pady=(20, 5), sticky="w")

        self.frame_input = ctk.CTkFrame(self)
        self.frame_input.grid(row=1, column=0, padx=20, pady=5, sticky="ew")
        self.frame_input.grid_columnconfigure(0, weight=1)

        self.entry_input = ctk.CTkEntry(self.frame_input, placeholder_text="Nenhum arquivo selecionado", state="disabled")
        self.entry_input.grid(row=0, column=0, padx=10, pady=10, sticky="ew")

        self.btn_browse = ctk.CTkButton(self.frame_input, text="Procurar...", command=self.procurar_csv)
        self.btn_browse.grid(row=0, column=1, padx=10, pady=10)

        # 2. Seleção de Arquivo de Saída (OFX)
        self.label_output = ctk.CTkLabel(self, text="Arquivo OFX de Saída:")
        self.label_output.grid(row=2, column=0, padx=20, pady=(15, 5), sticky="w")

        self.frame_output = ctk.CTkFrame(self)
        self.frame_output.grid(row=3, column=0, padx=20, pady=5, sticky="ew")
        self.frame_output.grid_columnconfigure(0, weight=1)
        
        self.entry_output = ctk.CTkEntry(self.frame_output, placeholder_text="Nenhum local selecionado", state="disabled")
        self.entry_output.grid(row=0, column=0, padx=10, pady=10, sticky="ew")

        self.btn_save_as = ctk.CTkButton(self.frame_output, text="Salvar Como...", command=self.salvar_ofx)
        self.btn_save_as.grid(row=0, column=1, padx=10, pady=10)

        # 3. Novas Opções de Conversão
        self.options_frame = ctk.CTkFrame(self)
        self.options_frame.grid(row=4, column=0, padx=20, pady=(15, 5), sticky="ew")
        self.options_frame.grid_columnconfigure(1, weight=1)

        self.label_options = ctk.CTkLabel(self.options_frame, text="Opções de Conversão", font=ctk.CTkFont(weight="bold"))
        self.label_options.grid(row=0, column=0, columnspan=2, padx=10, pady=(10, 5), sticky="w")

        # Tipo de Conta
        self.label_tipo_conta = ctk.CTkLabel(self.options_frame, text="Tipo de Conta:")
        self.label_tipo_conta.grid(row=1, column=0, padx=(20, 10), pady=5, sticky="w")
        self.combo_tipo_conta = ctk.CTkComboBox(self.options_frame, values=["Conta Corrente / Poupança", "Cartão de Crédito"])
        self.combo_tipo_conta.grid(row=1, column=1, padx=10, pady=5, sticky="ew")
        self.combo_tipo_conta.set("Conta Corrente / Poupança") # Valor padrão

        # Delimitador
        self.label_delimitador = ctk.CTkLabel(self.options_frame, text="Delimitador CSV:")
        self.label_delimitador.grid(row=2, column=0, padx=(20, 10), pady=5, sticky="w")
        self.combo_delimitador = ctk.CTkComboBox(self.options_frame, values=["; (Ponto e vírgula)", ", (Vírgula)"])
        self.combo_delimitador.grid(row=2, column=1, padx=10, pady=5, sticky="ew")
        self.combo_delimitador.set("; (Ponto e vírgula)") # Valor padrão

        # Formato Decimal
        self.label_formato_decimal = ctk.CTkLabel(self.options_frame, text="Formato Decimal:")
        self.label_formato_decimal.grid(row=3, column=0, padx=(20, 10), pady=5, sticky="w")
        self.combo_formato_decimal = ctk.CTkComboBox(self.options_frame, values=["Vírgula (Ex: 1.234,56)", "Ponto (Ex: 1,234.56)"])
        self.combo_formato_decimal.grid(row=3, column=1, padx=10, pady=5, sticky="ew")
        self.combo_formato_decimal.set("Vírgula (Ex: 1.234,56)") # Valor padrão

        # Palavras a Ignorar
        self.label_ignorar = ctk.CTkLabel(self.options_frame, text="Ignorar linhas com:")
        self.label_ignorar.grid(row=4, column=0, padx=(20, 10), pady=(5, 15), sticky="w")
        self.entry_ignorar = ctk.CTkEntry(self.options_frame, placeholder_text="Ex: Saldo, IOF (separado por vírgula)")
        self.entry_ignorar.grid(row=4, column=1, padx=10, pady=(5, 15), sticky="ew")


        # 4. Botão de Conversão e Status (ajusta as linhas)
        self.btn_convert = ctk.CTkButton(self, text="Converter", height=40, command=self.converter_arquivo, state="disabled")
        self.btn_convert.grid(row=5, column=0, padx=20, pady=(20, 10), sticky="ew")
        
        self.label_status = ctk.CTkLabel(self, text="Pronto.", text_color="gray")
        self.label_status.grid(row=6, column=0, padx=20, pady=(0, 20), sticky="w")

    def center_window(self, width, height):
        """Centraliza a janela na tela."""
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        x = (screen_width / 2) - (width / 2)
        y = (screen_height / 2) - (height / 2)
        self.geometry(f'{width}x{height}+{int(x)}+{int(y)}')

    def procurar_csv(self):
        """Abre a caixa de diálogo para selecionar o arquivo CSV."""
        path = filedialog.askopenfilename(
            title="Selecione um arquivo CSV",
            filetypes=[("Arquivos CSV", "*.csv"), ("Todos os arquivos", "*.*")]
        )
        if path:
            self.input_csv_path = path
            self.entry_input.configure(state="normal")
            self.entry_input.delete(0, "end")
            self.entry_input.insert(0, path)
            self.entry_input.configure(state="disabled")
            
            # Sugere automaticamente um nome de arquivo de saída
            default_output = os.path.splitext(path)[0] + ".ofx"
            self.output_ofx_path = default_output
            
            self.entry_output.configure(state="normal")
            self.entry_output.delete(0, "end")
            self.entry_output.insert(0, default_output)
            self.entry_output.configure(state="disabled")
            
            self.atualizar_status("CSV selecionado. Pronto para salvar.", "gray")
            self.verificar_prontidao()

    def salvar_ofx(self):
        """Abre a caixa de diálogo para salvar o arquivo OFX."""
        # Usa o nome sugerido como padrão
        default_name = "conversao.ofx"
        if self.output_ofx_path:
             default_name = os.path.basename(self.output_ofx_path)

        path = filedialog.asksaveasfilename(
            title="Salvar arquivo OFX",
            defaultextension=".ofx",
            initialfile=default_name,
            filetypes=[("Arquivos OFX", "*.ofx"), ("Todos os arquivos", "*.*")]
        )
        if path:
            self.output_ofx_path = path
            self.entry_output.configure(state="normal")
            self.entry_output.delete(0, "end")
            self.entry_output.insert(0, path)
            self.entry_output.configure(state="disabled")
            self.atualizar_status("Local de saída definido.", "gray")
            self.verificar_prontidao()

    def verificar_prontidao(self):
        """Ativa o botão de converter se ambos os caminhos estiverem definidos."""
        if self.input_csv_path and self.output_ofx_path:
            self.btn_convert.configure(state="normal")
        else:
            self.btn_convert.configure(state="disabled")

    def atualizar_status(self, mensagem, cor):
        """Atualiza a mensagem de status na parte inferior."""
        self.label_status.configure(text=mensagem, text_color=cor)

    def converter_arquivo(self):
        """Função principal que chama a lógica de conversão."""
        self.atualizar_status("Convertendo, por favor aguarde...", "yellow")
        self.btn_convert.configure(state="disabled")
        
        try:
            # --- INÍCIO DA LÓGICA DE CONVERSÃO ---
            
            # 1. Coletar dados da GUI
            tipo_conta_str = self.combo_tipo_conta.get()
            delimitador_str = self.combo_delimitador.get()
            formato_decimal_str = self.combo_formato_decimal.get()
            palavras_ignorar_str = self.entry_ignorar.get()

            # 2. "Traduzir" dados da GUI para a lógica
            tipo_conta = "credito" if "Crédito" in tipo_conta_str else "corrente"
            delimitador = ";" if ";" in delimitador_str else ","
            formato_decimal = "virgula" if "Vírgula" in formato_decimal_str else "ponto"
            palavras_a_ignorar = [p.strip() for p in palavras_ignorar_str.split(',') if p.strip()]

            # 3. Ler o arquivo CSV (como no seu script Flask)
            # Usamos 'utf-8-sig' para lidar com BOM (Byte Order Mark) comum em CSVs do Excel
            try:
                with open(self.input_csv_path, mode='r', encoding='utf-8-sig', newline='') as f:
                    linhas = f.read().splitlines()
            except UnicodeDecodeError:
                # Fallback para latin-1 se utf-8 falhar
                self.atualizar_status("Usando encoding latin-1...", "yellow")
                with open(self.input_csv_path, mode='r', encoding='latin-1', newline='') as f:
                    linhas = f.read().splitlines()

            if len(linhas) < 2:
                raise ValueError("Arquivo CSV parece estar vazio ou não contém linhas de dados.")

            cabecalho, linhas_csv = linhas[0], linhas[1:]

            # 4. Chamar sua lógica de análise
            transacoes = analisar_transacoes(
                cabecalho, 
                linhas_csv, 
                tipo_conta, 
                delimitador, 
                formato_decimal, 
                palavras_a_ignorar
            )

            if not transacoes:
                raise ValueError("Nenhuma transação válida foi encontrada no ficheiro para gerar um OFX.")

            # 5. Chamar sua lógica de geração de OFX
            ofx_content = gerar_ofx(transacoes, tipo_conta)

            # 6. Salvar o arquivo OFX resultante
            with open(self.output_ofx_path, 'w', encoding='utf-8') as f:
                f.write(ofx_content)
            
            # --- FIM DA LÓGICA DE CONVERSÃO ---

            # Se a conversão for bem-sucedida:
            self.atualizar_status(f"Sucesso! Salvo em {self.output_ofx_path}", "green")
            messagebox.showinfo("Sucesso", "Arquivo convertido e salvo com sucesso!")

        except Exception as e:
            # Se ocorrer um erro:
            self.atualizar_status(f"Erro na conversão: {e}", "red")
            messagebox.showerror("Erro na Conversão", f"Ocorreu um erro ao processar o arquivo:\n\n{e}")
        
        finally:
            # Re-ativa o botão de conversão
            self.verificar_prontidao()

    def generate_simple_ofx(self, transactions):
        """
        Função auxiliar que cria uma string OFX básica.
        Substitua isso pela sua lógica robusta de geração de OFX.
        """
        hoje = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        
        # Datas de início e fim das transações
        dtstart = min(t['date'] for t in transactions)
        dtend = max(t['date'] for t in transactions)

        header = f"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
  <SIGNONMSGSRSV1>
    <SONRS>
      <STATUS>
        <CODE>0</CODE>
        <SEVERITY>INFO</SEVERITY>
      </STATUS>
      <DTSERVER>{hoje}</DTSERVER>
      <LANGUAGE>POR</LANGUAGE>
    </SONRS>
  </SIGNONMSGSRSV1>
  <BANKMSGSRSV1>
    <STMTTRNRS>
      <TRNUID>1</TRNUID>
      <STATUS>
        <CODE>0</CODE>
        <SEVERITY>INFO</SEVERITY>
      </STATUS>
      <STMTRS>
        <CURDEF>BRL</CURDEF>
        <BANKACCTFROM>
          <BANKID>000</BANKID>
          <BRANCHID>0000</BRANCHID>
          <ACCTID>00000-0</ACCTID>
          <ACCTTYPE>CHECKING</ACCTTYPE>
        </BANKACCTFROM>
        <BANKTRANLIST>
          <DTSTART>{dtstart}</DTSTART>
          <DTEND>{dtend}</DTEND>
"""
        
        footer = """
        </BANKTRANLIST>
      </STMTRS>
    </STMTTRNRS>
  </BANKMSGSRSV1>
</OFX>
"""
        
        trans_xml = ""
        for t in transactions:
            # Remove caracteres inválidos para XML (simplificado)
            desc_safe = t['desc'].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            fitid_safe = t['fitid'].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            
            trans_xml += f"""
          <STMTTRN>
            <TRNTYPE>{"DEBIT" if float(t['amount']) < 0 else "CREDIT"}</TRNTYPE>
            <DTPOSTED>{t['date']}</DTPOSTED>
            <TRNAMT>{t['amount']}</TRNAMT>
            <FITID>{fitid_safe}</FITID>
            <NAME>{desc_safe}</NAME>
            <MEMO>{desc_safe}</MEMO>
          </STMTTRN>
"""
        
        return header + trans_xml + footer

# --- Ponto de Entrada da Aplicação ---
if __name__ == "__main__":
    app = ConversorApp()
    app.mainloop()

