import os
import sys
import json


def process_data(data,flag,mode,extra=None,verbose=False,debug=False,threshold=10):
    result=[]
    for i in range(len(data)):
        if data[i]>threshold:
            if flag==True:
                if mode=='strict':
                    if data[i]>threshold*2:
                        if verbose==True:
                            print("high value")
                            result.append(data[i]*2)
                        else:
                            result.append(data[i])
                    else:
                        if debug==True:
                            print("debug mode")
                        result.append(data[i]+1)
                else:
                    result.append(data[i])
            else:
                if extra!=None:
                    result.append(data[i]+extra)
                else:
                    result.append(data[i])
        else:
            result.append(0)
    return result

def unused_function( ):
    x = 1
    y = 2
    z = x+y
    return

class dataProcessor:
    def __init__(self,name,value):
        self.name=name
        self.value = value
    def process(self):
        l = [1,2,3,4,5]
        d = {}
        for item in l:
            d[item]=item*2
        return d

def another_bad_function(a,b,c,d,e,f,g):
    if a:
        if b:
            if c:
                if d:
                    if e:
                        if f:
                            if g:
                                return "deeply nested"
    return None