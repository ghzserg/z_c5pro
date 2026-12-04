#!/usr/bin/env python3
# (C) 2026 ghzserg https://github.com/ghzserg/zmod
"""Расширение userdata на eMMC Flashforge из chroot Z-Mod (Python 3)."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

DISK = '/dev/mmcblk0'
PART = '/dev/mmcblk0p7'
SYS = Path('/sys/class/block')
BS = 512
NAMES = ['kernel', 'rootfs', 'kernel2', 'rootfs2', 'ota', 'usershare', 'userdata']
STOCK = [(2048, 18431), (18432, 223231), (223232, 239615),
         (239616, 444415), (444416, 446463), (446464, 2543615)]
LANG = 'en'
CHECK_FILE = Path('/run/zmod-expand-emmc-check')


def tr(ru, en):
    return ru if LANG == 'ru' else en


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def read_at(f, lba, size):
    f.seek(lba * BS)
    data = f.read(size)
    require(len(data) == size, tr(f'Неполное чтение LBA {lba}', f'Short read at LBA {lba}'))
    return data


def write_at(f, lba, data):
    f.seek(lba * BS)
    require(f.write(data) == len(data), tr(f'Неполная запись LBA {lba}', f'Short write at LBA {lba}'))


def crc(data):
    return zlib.crc32(data) & 0xffffffff


def header(f, lba, sectors):
    h = read_at(f, lba, BS)
    require(h[:8] == b'EFI PART', tr(f'Нет сигнатуры GPT на LBA {lba}', f'Missing GPT signature at LBA {lba}'))
    rev, size, checksum, reserved = struct.unpack_from('<IIII', h, 8)
    require(rev == 0x10000 and 92 <= size <= BS and reserved == 0,
            tr('Неизвестный формат GPT', 'Unknown GPT format'))
    raw = bytearray(h[:size])
    struct.pack_into('<I', raw, 16, 0)
    require(crc(raw) == checksum, tr('Ошибка CRC заголовка GPT', 'GPT header CRC mismatch'))
    cur, alt, first, last = struct.unpack_from('<QQQQ', h, 24)
    table, count, esize, tcrc = struct.unpack_from('<QIII', h, 72)
    require(cur == lba and 0 < alt < sectors and alt != cur and
            34 <= first <= last < sectors and count in (8, 128) and esize == 128,
            tr('Неожиданная геометрия GPT', 'Unexpected GPT geometry'))
    n = (count * esize + BS - 1) // BS
    require(2 <= table < sectors and table + n <= sectors and
            not table <= cur < table + n, tr('Неверное положение массива GPT', 'Invalid GPT entry array location'))
    entries = read_at(f, table, n * BS)
    require(crc(entries[:count*esize]) == tcrc, tr('Ошибка CRC массива GPT', 'GPT entry array CRC mismatch'))
    return h, entries, (cur, alt, first, last, table, count, esize)


def new_header(h, cur, alt, last, table, entries, count):
    out = bytearray(h)
    struct.pack_into('<QQ', out, 24, cur, alt)
    struct.pack_into('<Q', out, 48, last)
    struct.pack_into('<Q', out, 72, table)
    struct.pack_into('<I', out, 88, crc(entries[:count*128]))
    struct.pack_into('<I', out, 16, 0)
    size = struct.unpack_from('<I', out, 12)[0]
    struct.pack_into('<I', out, 16, crc(out[:size]))
    return bytes(out)


def plan(f, sectors):
    h, entries, (cur, alt, first, last, table, count, esize) = header(f, 1, sectors)
    require(table == 2 and table + len(entries)//BS <= first,
            tr('Неожиданное расположение основной GPT', 'Unexpected primary GPT location'))
    prev = first - 1
    for i in range(count):
        e = entries[i*128:(i+1)*128]
        if i >= len(NAMES):
            require(not any(e), tr(f'Неожиданная запись раздела {i+1}', f'Unexpected partition entry {i+1}'))
            continue
        start, end = struct.unpack_from('<QQ', e, 32)
        name = e[56:128].decode('utf-16le').rstrip('\0')
        require(any(e[:16]) and any(e[16:32]) and name == NAMES[i] and
                prev < start <= end <= last, tr(f'Неожиданный раздел {i+1}: {name}', f'Unexpected partition {i+1}: {name}'))
        prev = end
    start, end = struct.unpack_from('<QQ', entries, 6*128+32)
    reserve = max(32, len(entries)//BS)
    new_alt = sectors - 1
    new_table = new_alt - reserve
    new_last = new_table - 1
    require(new_last >= end and new_last >= last, tr('Уменьшение раздела запрещено', 'Partition shrinking is not allowed'))
    require(alt >= end and (alt == new_alt or alt >= last), tr('Некорректная старая резервная GPT', 'Invalid old backup GPT'))
    # Проверяем PMBR, не трогаем код загрузчика и другие поля.
    mbr = read_at(f, 0, BS)
    require(mbr[510:] == b'\x55\xaa', tr('Нет сигнатуры MBR', 'Missing MBR signature'))
    records = [mbr[446+i*16:462+i*16] for i in range(4)]
    used = [i for i, r in enumerate(records) if any(r)]
    require(len(used) == 1 and records[used[0]][4] == 0xee and
            struct.unpack_from('<I', records[used[0]], 8)[0] == 1,
            tr('Необычная или гибридная MBR', 'Unexpected or hybrid MBR'))
    pmbr = bytearray(mbr)
    struct.pack_into('<I', pmbr, 446+used[0]*16+12, min(new_alt, 0xffffffff))
    # Существующая резервная GPT должна совпадать с основной.
    old_backup = None
    for lba in sorted({alt, new_alt}):
        block = read_at(f, lba, BS)
        if block[:8] == b'EFI PART':
            bh, be, (bc, ba, bf, bl, bt, bn, bz) = header(f, lba, sectors)
            require(lba == alt and ba == 1 and bf == first and bl == last and
                    bn == count and bz == esize and bh[56:72] == h[56:72] and
                    be == entries and bt > last and bt + len(be)//BS <= lba,
                    tr('Резервная GPT отличается от основной; нужна ручная проверка', 'Backup GPT differs from primary; manual inspection required'))
            old_backup = (bt, lba)
        else:
            require(not any(block), tr(f'Неизвестные данные на LBA {lba}', f'Unknown data at LBA {lba}'))
    new_entries = bytearray(entries)
    struct.pack_into('<Q', new_entries, 6*128+40, new_last)
    new_entries = bytes(new_entries)
    primary = new_header(h, 1, new_alt, new_last, table, new_entries, count)
    secondary = new_header(h, new_alt, 1, new_last, new_table, new_entries, count)
    changes = [(new_table, new_entries.ljust(reserve*BS, b'\0')),
               (new_alt, secondary), (table, new_entries), (1, primary), (0, bytes(pmbr))]
    changed = any(read_at(f, lba, len(data)) != data for lba, data in changes)
    return dict(start=start, end=end, new_last=new_last, alt=alt, last=last,
                new_alt=new_alt, new_table=new_table, old_backup=old_backup,
                changes=changes, changed=changed)


def check_zero(f, begin, end, skip=None, progress=False):
    """Проверяем диапазон [begin, end), пропуская только проверенную резервную GPT."""
    total = end - begin
    if skip:
        total -= max(0, min(end, skip[1]+1) - max(begin, skip[0]))
    checked = 0
    next_percent = 5
    started = time.monotonic() if progress else 0
    while begin < end:
        if skip and skip[0] <= begin <= skip[1]:
            begin = skip[1] + 1
            continue
        stop = min(end, begin + 8192)
        if skip and begin < skip[0] < stop:
            stop = skip[0]
        data = read_at(f, begin, (stop-begin)*BS)
        require(data.count(0) == len(data),
                tr(f'Ненулевые данные в неразмеченной области LBA {begin}..{stop-1}; остановка', f'Nonzero data in unallocated area LBA {begin}..{stop-1}; stopping'))
        checked += stop - begin
        begin = stop
        if progress and total and checked * 100 >= next_percent * total:
            percent = checked * 100 // total
            speed = checked * BS / 2**20 / max(time.monotonic() - started, 0.001)
            print(tr(f'Проверка: {percent}% ({checked*BS/2**30:.2f} / {total*BS/2**30:.2f} ГиБ), {speed:.1f} МиБ/с',
                     f'Scan: {percent}% ({checked*BS/2**30:.2f} / {total*BS/2**30:.2f} GiB), {speed:.1f} MiB/s'),
                  flush=True)
            next_percent = (percent // 5 + 1) * 5


def backup(f, p, directory, sectors):
    # Сохраняем все области, которые будут перезаписаны, и старую резервную GPT.
    ranges = [(lba, len(data)) for lba, data in p['changes']]
    ranges.append((p['alt'], BS))
    if p['old_backup']:
        a, b = p['old_backup']
        ranges.append((a, (b-a+1)*BS))
    data = {'disk': DISK, 'sectors': sectors, 'sector_size': BS,
            'regions': [{'lba': lba, 'hex': read_at(f, lba, size).hex()}
                        for lba, size in ranges]}
    directory = Path(directory)
    require(directory.is_dir(), tr('Каталог резервной копии не существует', 'Backup directory does not exist'))
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    dest = directory / ('mmcblk0-gpt-' + stamp + '.json')
    fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(data, out, indent=2)
        out.flush()
        os.fsync(out.fileno())
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    print(tr('Резервная копия GPT:', 'GPT backup:'), dest, flush=True)


def apply(f, p):
    for lba, data in p['changes']:
        if read_at(f, lba, len(data)) == data:
            continue
        write_at(f, lba, data)
        f.flush()
        os.fsync(f.fileno())
        require(read_at(f, lba, len(data)) == data, tr(f'Ошибка проверки записи LBA {lba}', f'Write verification failed at LBA {lba}'))


def sysnum(device, field):
    return int((SYS / device / field).read_text())


def kernel_geometry():
    return sysnum('mmcblk0p7', 'start'), sysnum('mmcblk0p7', 'size')


def check_mounted():
    dev = os.stat(PART).st_rdev
    # resize2fs должен видеть смонтированную ФС внутри chroot.
    for line in Path('/proc/mounts').read_text().splitlines():
        source, mount, fstype, opts, *_ = line.split()
        if fstype != 'ext4' or 'rw' not in opts.split(','):
            continue
        try:
            if stat.S_ISBLK(os.stat(source).st_mode) and os.stat(source).st_rdev == dev:
                mount = mount.replace('\\040', ' ').replace('\\134', '\\')
                if os.stat(mount).st_dev == dev:
                    return
        except OSError:
            continue
    raise RuntimeError(tr('В chroot не видна смонтированная rw ext4 на ', 'No mounted rw ext4 visible in chroot on ') + PART)


def ext4_geometry():
    with open(PART, 'rb', buffering=0) as f:
        f.seek(1024)
        sb = f.read(1024)
    require(len(sb) == 1024 and struct.unpack_from('<H', sb, 56)[0] == 0xef53,
            tr('Не найдена файловая система ext4', 'ext4 filesystem not found'))
    logbs = struct.unpack_from('<I', sb, 24)[0]
    require(logbs <= 6, tr('Неизвестный размер блока ext4', 'Unknown ext4 block size'))
    blocks = struct.unpack_from('<I', sb, 4)[0]
    if struct.unpack_from('<I', sb, 96)[0] & 0x80:
        blocks |= struct.unpack_from('<I', sb, 0x150)[0] << 32
    require(blocks > 0, tr('Некорректный размер ext4', 'Invalid ext4 size'))
    return blocks, 1024 << logbs


def main():
    global LANG
    try:
        lang = Path('/opt/config/mod_data/lang.cfg').read_text()
        if any(line.strip() == 'language: ru' for line in lang.splitlines()):
            LANG = 'ru'
    except OSError:
        pass
    ap = argparse.ArgumentParser(description=tr(
        'Экспериментальное расширение userdata (eMMC)',
        'Experimental userdata expansion (eMMC)'))
    stage = ap.add_mutually_exclusive_group()
    stage.add_argument('--expand-gpt', action='store_true',
                       help=tr('Расширить GPT после диагностики', 'Expand GPT after diagnostics'))
    stage.add_argument('--expand-ext4', action='store_true',
                       help=tr('Расширить ext4 после перезагрузки', 'Expand ext4 after reboot'))
    ap.add_argument('--backup-dir', default='/opt/config/mod_data', help=tr('Каталог для копии GPT (лучше внешний носитель)', 'GPT backup directory (external media recommended)'))
    args = ap.parse_args()
    require(os.geteuid() == 0, tr('Нужны права root', 'Root privileges required'))
    require(stat.S_ISBLK(os.stat(DISK).st_mode) and stat.S_ISBLK(os.stat(PART).st_mode),
            tr('Не найдены блочные устройства', 'Block devices not found'))
    require(sysnum('mmcblk0', 'queue/logical_block_size') == BS, tr('Поддерживаются только сектора 512 байт', 'Only 512-byte sectors are supported'))
    sectors = sysnum('mmcblk0', 'size')
    resize2fs = shutil.which('resize2fs') or '/sbin/resize2fs'
    require(os.access(resize2fs, os.X_OK), tr('Не найден resize2fs', 'resize2fs not found'))
    check_mounted()
    with open(DISK, 'r+b' if args.expand_gpt else 'rb', buffering=0) as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p = plan(f, sectors)
        # Не трогаем незнакомую заводскую разметку.
        _, entries, _ = header(f, 1, sectors)
        require([struct.unpack_from('<QQ', entries, i*128+32)
                 for i in range(6)] == STOCK and p['start'] == 2543616,
                tr('Неизвестная заводская разметка C5/C5 Pro',
                   'Unknown C5/C5 Pro factory layout'))
        start, size = kernel_geometry()
        target = p['new_last'] - p['start'] + 1
        current = p['end'] - p['start'] + 1
        require(start == p['start'] and 0 < size <= current,
                tr('Геометрия ядра не совпадает с GPT; нужна ручная проверка', 'Kernel geometry differs from GPT; manual inspection required'))
        blocks, blocksize = ext4_geometry()
        require(blocks * blocksize <= size*BS, tr('Размер ext4 больше раздела в ядре', 'ext4 exceeds kernel partition size'))
        print(tr(f'eMMC: {sectors*BS/2**30:.2f} ГиБ; userdata: {current*BS/2**30:.2f} -> {target*BS/2**30:.2f} ГиБ', f'eMMC: {sectors*BS/2**30:.2f} GiB; userdata: {current*BS/2**30:.2f} -> {target*BS/2**30:.2f} GiB'))
        print(tr(f'GPT: LBA {start}..{p["end"]} -> {start}..{p["new_last"]}; ext4: {blocks*blocksize/2**30:.2f} ГиБ', f'GPT: LBA {start}..{p["end"]} -> {start}..{p["new_last"]}; ext4: {blocks*blocksize/2**30:.2f} GiB'))
        # Отметка диагностики действует до перезагрузки и только для проверенной GPT.
        token = hashlib.sha256(read_at(f, 0, 2*BS) + entries +
                               struct.pack('<Q', sectors)).hexdigest()
        if args.expand_ext4:
            require(not p['changed'],
                    tr('Этап 2 не завершён. Выполните EXPAND_EMMC EXPAND_GPT=1 после диагностики.',
                       'Stage 2 is incomplete. Run EXPAND_EMMC EXPAND_GPT=1 after diagnostics.'))
            require(size == target,
                    tr('Перезагрузите принтер перед этапом 3: EXPAND_EMMC EXPAND_EXT4=1.',
                       'Reboot the printer before stage 3: EXPAND_EMMC EXPAND_EXT4=1.'))
        elif args.expand_gpt:
            if not p['changed']:
                print(tr('Этап 2 уже выполнен. GPT расширена.',
                         'Stage 2 is already complete. GPT is expanded.'))
                if size != target:
                    print(tr('Перезагрузите принтер.',
                             'Reboot the printer.'))
                print(tr('Следующий этап: EXPAND_EMMC EXPAND_EXT4=1',
                         'Next stage: EXPAND_EMMC EXPAND_EXT4=1'))
                return 0
            try:
                checked = CHECK_FILE.read_text().strip() == token
            except OSError:
                checked = False
            require(checked,
                    tr('Этап 1 не завершён. Сначала выполните EXPAND_EMMC.',
                       'Stage 1 is incomplete. Run EXPAND_EMMC first.'))
            require(size == current,
                    tr('Размер раздела в ядре отличается от GPT.',
                       'Kernel partition size differs from GPT.'))
            print(tr('Этап 2: проверка всей добавляемой области. Это может занять длительное время. Не выключайте принтер.',
                     'Stage 2: checking the entire added area. This may take a long time. Do not power off the printer.'), flush=True)
            check_zero(f, p['end']+1, p['new_table'], p['old_backup'], progress=True)
            check_zero(f, p['new_table'], sectors, p['old_backup'])
            print(tr('Проверка завершена. Сохраняем резервную копию и записываем GPT.',
                     'Check complete. Saving a backup and writing GPT.'), flush=True)
            os.sync()
            backup(f, p, args.backup_dir, sectors)
            apply(f, p)
            require(not plan(f, sectors)['changed'],
                    tr('Проверка записанной GPT не пройдена', 'Written GPT verification failed'))
            CHECK_FILE.unlink(missing_ok=True)
            print(tr('Этап 2 успешно завершён. GPT записана и проверена. ext4 не изменена.',
                     'Stage 2 completed successfully. GPT written and verified. ext4 is unchanged.'))
            print(tr('Перезагрузите принтер, затем выполните EXPAND_EMMC EXPAND_EXT4=1.',
                     'Reboot the printer, then run EXPAND_EMMC EXPAND_EXT4=1.'), flush=True)
            return 0
        else:
            if p['changed']:
                CHECK_FILE.unlink(missing_ok=True)
                require(size == current,
                        tr('Размер раздела в ядре отличается от GPT.',
                           'Kernel partition size differs from GPT.'))
                print(tr('Этап 1: проверка GPT и служебных областей eMMC.',
                         'Stage 1: checking GPT and reserved eMMC areas.'), flush=True)
                if p['end'] < p['last']:
                    check_zero(f, p['end']+1, p['last']+1, p['old_backup'])
                check_zero(f, p['new_table'], sectors, p['old_backup'])
                with tempfile.NamedTemporaryFile(mode='w', dir=CHECK_FILE.parent,
                                                 prefix='zmod-expand-emmc-', delete=False) as out:
                    out.write(token)
                os.replace(out.name, CHECK_FILE)
                print(tr('Этап 1 успешно завершён. eMMC не изменена.',
                         'Stage 1 completed successfully. eMMC is unchanged.'))
                print(tr('Сделайте внешнюю резервную копию данных. Штатное обновление прошивки может привести к потере данных.',
                         'Back up your data externally. Stock firmware updates may cause data loss.'))
                print(tr('Следующий этап: EXPAND_EMMC EXPAND_GPT=1',
                         'Next stage: EXPAND_EMMC EXPAND_GPT=1'))
            elif size != target:
                print(tr('Этап 2 выполнен. Перезагрузите принтер, затем выполните EXPAND_EMMC EXPAND_EXT4=1.',
                         'Stage 2 is complete. Reboot the printer, then run EXPAND_EMMC EXPAND_EXT4=1.'))
            elif blocks < target*BS//blocksize:
                print(tr('Этап 2 выполнен. Следующий этап: EXPAND_EMMC EXPAND_EXT4=1',
                         'Stage 2 is complete. Next stage: EXPAND_EMMC EXPAND_EXT4=1'))
            else:
                print(tr('Все этапы уже выполнены. GPT и ext4 расширены.',
                         'All stages are already complete. GPT and ext4 are expanded.'))
            return 0
        print(tr('Этап 3: расширение ext4. Не выключайте принтер.',
                 'Stage 3: expanding ext4. Do not power off the printer.'), flush=True)
        require(kernel_geometry() == (start, target), tr('Неверный размер раздела после обновления', 'Unexpected partition size after update'))
        blocks, blocksize = ext4_geometry()
        if blocks < target*BS//blocksize:
            check_mounted()
            subprocess.run([resize2fs, PART], check=True)
            os.sync()
        blocks, blocksize = ext4_geometry()
        require(blocks == target*BS//blocksize, tr('ext4 не достигла ожидаемого размера', 'ext4 did not reach expected size'))
        print(tr(f'Этап 3 успешно завершён. ext4: {blocks*blocksize/2**30:.2f} ГиБ.',
                 f'Stage 3 completed successfully. ext4: {blocks*blocksize/2**30:.2f} GiB.'))
        print(tr('Все этапы выполнены. eMMC расширена.',
                 'All stages are complete. eMMC is expanded.'), flush=True)
        return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print(tr(f'ОШИБКА: {exc}', f'ERROR: {exc}'), file=sys.stderr)
        sys.exit(1)
