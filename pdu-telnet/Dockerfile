FROM reg.reaweb.uk/cron
ENV TZ=Europe/London
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone
RUN apt-get update -y
RUN apt-get install -y python3-pip iputils-ping cron telnet
COPY . /app
WORKDIR /app
RUN pip3 install -r requirements.txt
RUN pip3 install -r PowerPakPythonAPI/requirements.txt

RUN echo "*/1 * * * * root python3 /app/pdu-telnet.py > /proc/1/fd/1 2>/proc/1/fd/2" > /etc/crontab
ENTRYPOINT ["bash"]
CMD ["entrypoint.sh"]
