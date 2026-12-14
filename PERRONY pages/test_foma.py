import os
import subprocess
from foma import FST
from foma_apply import apply_down

PAIRS = {'baillier': 'baʎe',
    'abbé': 'abe',
    'oficiel': 'ofiʃiɛl',
    'cent': 'sɛn',
    'come': 'komə',
    'succés': 'sykse',
    'becca': 'bɛka',
    'cheur': 'ʃøʁ',
    'çala': 'sala',
    'quand': 'kan',
    'dous': 'du',
    'force': 'fɔʁsə',
    'generala': 'ʒɛnɛʁalə',
    'garda': 'gaʁda',
    'cougnu': 'kuɲy',
    'humen': 'ymɛn',
    'mahon': 'mahɔn',
    'jamis': 'ʒami',
    'kilos': 'kilo',
    'lo': 'lo',
    'belle': 'bɛlə',
    'come': 'komə',
    'nei': 'nei',
    'tsanna': 'tsana',
    'long': 'lɔn',
    'meningite': 'menɛnʒitə',
    'longa': 'lɔnga',
    'pouser': 'puʒe',
    'opposition': 'ɔpozisiɔn',
    'que': 'ke',
    'sieye': 'ʃiejə',
    'suspeitâ': 'ʃyspejta',
    'aveir':'avej',
    'pouser': 'puʒe',
    'apris': 'apʁi',
    'arreter': 'aʁete',
    'sines': 'sinə',
    'pouser': 'puʒe',
    'quase': 'kaze',
    'sines': 'sinə',
    'passer': 'pase',
    'fret': 'fʁɛtː',
    'atot': 'ato',
    'atot': 'ato',
    'lettra': 'letːʁa',
    'vià': 'via',
    'evviva': 'ɛviva',
    'prix': 'pʁi',
    'ruya': 'ʁya',
    'yeu': 'jø',
    'zero': 'zeʁo',
    'anevà': 'aneva',
    'anevà': 'aneva',
    'pâs': 'pa',
    'travail': 'tʁavajl',
    'inaugurâ': 'inogyʁa',
    'geometre': 'ʒomɛtʁə',
    'degordì': 'degɔʁdi',
    'cent': 'sɛn',
    'tè': 'tɛ',
    'délé': 'dele',
    'tëta': 'tita',
    'nei': 'nej',
    'yeu': 'jø',
    'religion': 'ʁəliʒɔn',
    'tsemin': 'tsəmɛn',
    'tchi': 'tʃi',
    'partì': 'paʁti',
    'energie': 'enɛʁʒi',
    'premier': 'pʁəmi',
    'premieres': 'pʁəmi',
    'vieilles': 'viʎə',
    'payier': 'paje',
    'marier': 'maʁie',
    'sieye': 'ʃiejə',
    'ciel': 'ʃiɛl',
    'atro': 'atʁə',
    'bons': 'bɔn',
    'lo': 'lo',
    'burò': 'byʁo',
    'voelo': 'vuelo',
    'temoens': 'təmuɛn',
    'coeur': 'køʁ',
    'ouè': 'wɛ',
    'dous': 'du',
    'huet': 'wɛt',
    'brun': 'bʁøn',
    'que': 'ke',
    'bagues': 'bagə',
    'su': 'sy',
    'possù': 'posy',
    'meinave': 'mejna',
    'ratel': 'ʁati',
    'rateler': 'ʁatɛle',
    'avril':'avʁi',
    'deuil':'døʎ',
    'conseil':'kɔnsɛʎ',
    'peil':'pej',
    'llietâ': 'ʎɛta',
    'peillata': 'peʎata',
    'illuminâ': 'ilymina',
    'éillise': 'eʎizə',
    'baillier': 'baʎe',
    'billier': 'biʎe',
    'diesena': 'dʒezɛna',
    'pouere': 'puiʁɛ',
    'frére': 'fʁiʁɛ',
    'opposition': 'opozisiɔn',
    'version':'vɛʁʃɔn',
    'mission':'miʃɔn'}

VOWELS = ['a', 'ɛ', 'ɔ', 'e', 'ø', 'o', 'u', 'i', 'y']

def in_results(value, results):
    if isinstance(value, str):
        return value in results
    else:
        return any(val in results for val in value)

def main(verbose=False):
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run(['foma', '-e', 'source g2p.foma', '-e', 'save stack g2p.fomabin', '-e', 'quit'], stdout=subprocess.DEVNULL)
    fst = FST.load('g2p.fomabin')

    all_pass = True
    for key in PAIRS:
        og_value = PAIRS[key]
        if 'ə' in og_value:
            value = [og_value.replace('ə', vowel) for vowel in VOWELS]
        else:
            value = og_value
        results = [result for result in apply_down(fst, key)]
        in_result = in_results(value, results)   
        if in_result and verbose:
            print(f"{key:10}\tCORRECT\t{og_value:10}\t{results}")
        elif not in_result:
            if all_pass:
                print(f"{"KEY":10}\tTEST RESULT\t{"EXPECTED":10}\t{"GOT:"}")
                print("-"*75)
            all_pass = False
            print(f"{key:10}\tINCORRECT\t{og_value:10}\t{results}")
    if all_pass:
        print("ALL CORRECT")

if __name__ == "__main__":
    main()