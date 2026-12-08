"""
This file is a miscellaneous file for any additional functions.
"""
import numpy as np


def current_convert_list(current_list, unit):
    current_list_array = np.array(current_list)

    if unit == 1:  # 'eng'
        current_convert_array = np.round(current_list_array*1000,0)

    elif unit == 0:  # 'hex'
        current_convert_array = np.round(np.interp(x=current_list_array,xp=[4,20],fp=[0,65535]),0)
    
    current_convert_list = list(current_convert_array)

    current_convert_list_int = []
    for i in current_convert_list:
        current_convert_list_int.append(int(i))

    return current_convert_list_int
